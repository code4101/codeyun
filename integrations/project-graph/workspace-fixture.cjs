/** Host the real React workspace with a disposable, authenticated fixture API. */
const fs = require('node:fs/promises');
const { createServer: createHttpServer } = require('node:http');
const path = require('node:path');
const { createRequire } = require('node:module');
const { pathToFileURL } = require('node:url');

const root = path.resolve(__dirname, '../../frontend');
const lingnetWeb = path.resolve(root, process.env.CODEYUN_LINGNET_WEB || '../../lingnet/lingnet/web');
const frontendRequire = createRequire(path.join(root, 'package.json'));
const entryId = '\0project-graph-fixture';
const entry = `
import { createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { createAccountSession } from '/src/features/account/accountSession.ts';
import { readBrowserQuery } from '/src/router/resolveCompatibility.ts';
import GraphWorkspace from '/src/plugins/modules/project-graph/GraphWorkspace.tsx';
import '/src/style.css';

const user = new URLSearchParams(location.search).get('user') || '1';
const response = await fetch('/fixture/sessions');
if (!response.ok) throw new Error('Fixture sessions unavailable');
const tokens = await response.json();
if (!tokens[user]) throw new Error('Unknown fixture account');
const account = createAccountSession();
account.setTokens(tokens[user]);
await account.fetchUserProfile();
if (!account.getSnapshot().user) throw new Error('Fixture account unavailable');
const root = createRoot(document.getElementById('app'));

function locationState() {
  return { path: location.pathname, fullPath: location.pathname + location.search + location.hash,
    query: readBrowserQuery(location.search), hash: location.hash, params: {} };
}
const guards = new Set();
async function update(path, replace) {
  const url = new URL(path, location.href);
  if (url.origin !== location.origin) return;
  if (!url.searchParams.has('user')) url.searchParams.set('user', user);
  const target = url.pathname + url.search + url.hash;
  if (!replace) for (const guard of guards) if (!await guard(target)) return;
  if (replace) history.replaceState(null, '', target);
  else history.pushState(null, '', target);
  render();
}
const navigation = {
  push: path => void update(path, false),
  replace: path => void update(path, true),
  replaceCurrent: (from, path) => { if (locationState().fullPath === from) void update(path, true); },
  resolve: path => path,
  beforeLeave(guard) { guards.add(guard); return () => guards.delete(guard); },
};
function render() { root.render(createElement(GraphWorkspace, { account, navigation, route: locationState() })); }
window.addEventListener('popstate', render);
render();
`;

async function startWorkspaceFixture(manifest, output) {
  const { url } = JSON.parse(await fs.readFile(manifest, 'utf8'));
  const endpoint = new URL(url);
  if (endpoint.protocol !== 'http:' || endpoint.hostname !== '127.0.0.1' || !endpoint.port) {
    throw new Error('Project graph checks require the loopback acceptance server');
  }
  const sessions = await fetch(new URL('/fixture/sessions', endpoint));
  if (!sessions.ok) throw new Error('Fixture API unavailable');
  const tokens = await sessions.json();
  const { createServer, build } = await import(pathToFileURL(frontendRequire.resolve('vite')).href);
  const bundle = path.join(output, 'bundle');
  await fs.mkdir(output, { recursive: true });
  await build({
    root, configFile: false, logLevel: 'error', define: { 'process.env.NODE_ENV': JSON.stringify('production') },
    plugins: [{
      name: 'project-graph-fixture',
      resolveId: id => id.endsWith('virtual:project-graph-fixture') ? entryId : undefined,
      load: id => id === entryId ? entry : undefined,
    }],
    resolve: { alias: { '@': path.join(root, 'src'), '@lingnet': lingnetWeb } },
    build: { copyPublicDir: false, target: 'esnext', outDir: bundle, emptyOutDir: false,
      rollupOptions: { output: { inlineDynamicImports: true } },
      lib: { entry: 'virtual:project-graph-fixture', formats: ['es'], fileName: 'workspace', cssFileName: 'workspace' } },
  });
  const server = createHttpServer();
  const vite = await createServer({
    root, configFile: false, logLevel: 'error', cacheDir: path.join(output, 'vite-cache'), optimizeDeps: { entries: [] },
    plugins: [{
      name: 'project-graph-fixture-host',
      configureServer(server) {
        server.middlewares.use(async (req, res, next) => {
          const pathname = new URL(req.url, 'http://localhost').pathname;
          if (pathname === '/fixture-workspace' || pathname === '/fixture-gallery') {
            res.setHeader('Content-Type', 'text/html');
            res.end('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>html,body,#app{height:100%;margin:0}#app{display:flex}</style><div id="app"></div><link rel="stylesheet" href="/workspace.css"><script type="module" src="/workspace.js"></script></html>');
            return;
          }
          if (pathname === '/workspace.js' || pathname === '/workspace.css') {
            try {
              const asset = await fs.readFile(path.join(bundle, pathname.slice(1)));
              res.setHeader('Content-Type', pathname.endsWith('.css') ? 'text/css' : 'text/javascript');
              res.end(asset);
            } catch (error) { next(error); }
            return;
          }
          next();
        });
      },
    }],
    server: { middlewareMode: { server }, hmr: false, ws: false,
      proxy: { '/api': { target: url, ws: true }, '/fixture/sessions': url } },
  });
  server.on('request', vite.middlewares);
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return { url, tokens, origin: `http://127.0.0.1:${server.address().port}`, close: async () => {
    await vite.close();
    await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()));
  } };
}

function waitForGraphCollaboration(page, state = 'attached') {
  // The connection status stays in the DOM but is hidden when the user is alone.
  return page.frameLocator('iframe[title="ProjectGraph 编辑器"]')
    .getByRole('status', { includeHidden: true })
    .filter({ hasText: /^(协作已连接|只读 · 已连接协作)/ })
    .waitFor({ state });
}

module.exports = { startWorkspaceFixture, waitForGraphCollaboration };
