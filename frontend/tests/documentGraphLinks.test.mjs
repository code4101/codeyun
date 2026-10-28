import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'http://localhost/' })
for (const key of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node']) globalThis[key] = dom.window[key]
const { createApp, h } = await import('vue')
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const out = await build({
  entryPoints: [path.join(frontend, 'src/plugins/modules/project-graph/DocumentGraphLinks.vue')], bundle: true, write: false, format: 'esm', platform: 'node',
  plugins: [{ name: 'vue', setup(b) {
    b.onResolve({ filter: /^vue$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/vue/index.mjs')).href, external: true }))
    b.onLoad({ filter: /\.vue$/ }, async ({ path: filename }) => {
      const { descriptor } = parse(await readFile(filename, 'utf8'), { filename })
      return { contents: compileScript(descriptor, { id: 'x', inlineTemplate: true }).content, loader: 'ts' }
    })
  } }],
})
const { default: Links } = await import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString('base64')}`)
const graphs = [{ id: '11', title: '整体规划' }, { id: '22', title: '协同' }]
const render = props => { document.body.innerHTML = '<div id="app"></div>'; const app = createApp({ render: () => h(Links, props) }); app.mount('#app'); return app }

test('lists every referencing graph as a link', () => {
  const app = render({ graphs, href: id => `/notes/project-graph?doc=${id}` })
  const links = [...document.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])
  assert.deepEqual(links, [['整体规划', '/notes/project-graph?doc=11'], ['协同', '/notes/project-graph?doc=22']])
  app.unmount()
})

test('a link builder that throws (unknown route) never breaks the list', () => {
  const app = render({ graphs, href: () => { throw new Error('No match for {"name":"ProjectGraph"}') } })
  assert.deepEqual([...document.querySelectorAll('a')].map(a => a.getAttribute('href')), ['/notes/project-graph?doc=11', '/notes/project-graph?doc=22'])
  app.unmount()
})

test('no referencing graph renders nothing', () => {
  const app = render({ graphs: [] })
  assert.equal(document.querySelector('.share-graphs'), null)
  app.unmount()
})
