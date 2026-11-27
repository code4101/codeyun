import assert from 'node:assert/strict'
import path from 'node:path'
import os from 'node:os'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import { stableSharedChunks } from '../tooling/stableSharedChunks.ts'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

async function fixture(value: string, stable: boolean) {
  const root = path.join(os.tmpdir(), 'codeyun', 'virtual-build-fixture').replaceAll('\\', '/')
  const source = new Map([
    ['index.html', '<div id="app"></div><script type="module" src="./main.ts"></script>'],
    ['main.ts', 'import React from "react"; import { createRoot } from "react-dom/client"; import App from "./App.tsx"; import "./style.css"; createRoot(document.getElementById("app")).render(React.createElement(App)); window.pages=['
      + Array.from({ length: 6 }, (_, i) => `()=>import("./page${i}.tsx")`).join(',') + ']'],
    ['App.tsx', 'import React from "react"; import {api} from "./api.ts"; export default function App() { return <div>{api()}</div> }'],
    ['api.ts', 'export function api() { return "shared API" }'],
    ['style.css', '.shared{color:red}'],
    ...Array.from({ length: 6 }, (_, i): [string, string] => [`page${i}.tsx`,
      'import React from "react"; import {api} from "./api.ts"; import "./style.css"; export default function Page() { return <div className="shared">'
      + (i === 0 ? value : `page ${i}`) + '{api()}</div> }']),
  ].map(([name, code]) => [root + '/' + name, code]))
  const result = await build({ configFile: false, root, publicDir: false, logLevel: 'silent',
    resolve: { alias: [
      { find: 'react-dom/client', replacement: path.join(frontend, 'node_modules/react-dom/client.js') },
      { find: /^react$/, replacement: path.join(frontend, 'node_modules/react/index.js') },
    ] },
    plugins: [{ name: 'virtual-fixture', enforce: 'pre', resolveId(id, importer) {
      const target = id.startsWith('.') && importer ? path.posix.normalize(path.posix.join(path.posix.dirname(importer), id)) : id
      return source.has(target) ? target : null
    }, load: id => source.get(id) ?? null }],
    build: { write: false, emptyOutDir: false, reportCompressedSize: false, minify: false,
      rollupOptions: { input: root + '/index.html', output: stable
        ? { manualChunks: stableSharedChunks(root + '/index.html'), onlyExplicitManualChunks: false, hoistTransitiveImports: false }
        : undefined } },
  })
  assert.ok(!Array.isArray(result) && 'output' in result)
  return new Map(result.output.filter(chunk => chunk.type === 'chunk').map(chunk => [chunk.name, chunk]))
}

test('Vite HTML, shared CSS and React TSX preserve unrelated page chunks', async () => {
  const before = await fixture('before', true), after = await fixture('after', true)
  for (let i = 1; i < 6; i++) assert.equal(before.get(`page${i}`)?.fileName, after.get(`page${i}`)?.fileName)
  assert.notEqual(before.get('page0')?.fileName, after.get('page0')?.fileName)
})
