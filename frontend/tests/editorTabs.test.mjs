import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>')
for (const key of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node']) globalThis[key] = dom.window[key]
dom.window.HTMLElement.prototype.scrollIntoView = function () {}
const { act, createElement } = await import('react')
const { createRoot } = await import('react-dom/client')
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const resolvePackage = createRequire(import.meta.url).resolve
const compiled = await build({
  entryPoints: [path.join(frontend, 'src/components/editor-workspace/EditorTabsView.tsx')], bundle: true, write: false, format: 'esm', platform: 'node',
  loader: { '.css': 'empty' },
  plugins: [{ name: 'tabs-test', setup(builder) {
    builder.onResolve({ filter: /^(react|react-dom\/client)$/ }, args => ({ path: pathToFileURL(resolvePackage(args.path)).href, external: true }))
    builder.onResolve({ filter: /^@lingnet\// }, args => ({ path: path.resolve(frontend, '../../lingnet/lingnet/web', `${args.path.slice(9)}.ts`) }))
  } }],
})
const { EditorTabsView } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
const tabs = count => Array.from({ length: count }, (_, index) => ({ id: String(index), title: `Tab ${index}` }))

function mountTabs(t, state, evict) {
  const root = createRoot(document.querySelector('#app'))
  function render() {
    root.render(createElement(EditorTabsView, {
      ...state,
      onActivate: id => { state.active = id; render() },
      onClose() {}, onMove() {},
      evict: async id => { await evict(id); render() },
    }))
  }
  t.after(() => act(async () => root.unmount()))
  return () => act(async () => render())
}

test('shared tabs evict by activation, preserve display order and protect fixed/current tabs', async t => {
  const state = { tabs: tabs(10), active: '9' }
  state.tabs[0].closable = false
  const closed = []
  const render = mountTabs(t, state, id => { closed.push(id); state.tabs = state.tabs.filter(tab => tab.id !== id) })
  await render()
  await act(async () => document.querySelector('[role="tab"][title="Tab 1"]').click())
  assert.deepEqual(state.tabs.map(tab => tab.id), tabs(10).map(tab => tab.id))
  // Drag/display order is unrelated to LRU priority.
  state.tabs = [...state.tabs].reverse(); await render()
  state.tabs.push({ id: '10', title: 'Tab 10' }); state.active = '10'; await render()
  assert.deepEqual(closed, ['2'])
  assert.equal(state.tabs.length, 10)
  state.tabs.push({ id: '11', title: 'Tab 11' }); state.active = '11'; await render()
  assert.deepEqual(closed, ['2', '3'])
  assert.ok(state.tabs.some(tab => tab.id === '0'))
  assert.ok(state.tabs.some(tab => tab.id === '1'))
})

test('restored overflow closes serially, pauses for business operations and stops on rejection', async t => {
  const state = { tabs: tabs(13), active: '12', evictionPaused: true }
  const closed = []
  let running = 0, peak = 0, reject = true
  const render = mountTabs(t, state, async id => {
    running++; peak = Math.max(peak, running); closed.push(id)
    await new Promise(resolve => setTimeout(resolve, 0)); running--
    if (reject) throw new Error('save failed')
    state.tabs = state.tabs.filter(tab => tab.id !== id)
  })
  await render()
  assert.deepEqual(closed, [])
  state.evictionPaused = false; await render(); await settle()
  assert.deepEqual(closed, ['0'])
  assert.equal(state.tabs.length, 13)
  reject = false; state.evictionPaused = true; await render(); state.evictionPaused = false; await render()
  for (let index = 0; index < 6; index++) await settle()
  assert.deepEqual(closed, ['0', '0', '1', '2'])
  assert.equal(state.tabs.length, 10)
  assert.equal(peak, 1)
  assert.ok(state.tabs.some(tab => tab.id === '12'))
})
