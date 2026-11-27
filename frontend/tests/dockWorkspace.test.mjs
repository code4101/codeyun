import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { compileScript, parse } from '@vue/compiler-sfc'
import { createRenderer, defineComponent, h, nextTick, onMounted, onUnmounted, ref } from 'vue'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const vueURL = pathToFileURL(path.join(frontend, 'node_modules/vue/index.mjs')).href
// Compile the standalone Lingnet view and exercise its lifecycle through Vue's host renderer.
// This deliberately does not claim pixel/layout verification in a real browser.
const compiled = await build({
  stdin: { contents: "export { default as Workspace } from '../../lingnet/lingnet/web/standalone/workbench/DockWorkspace.vue'; export { useDockLayout } from '../../lingnet/lingnet/web/standalone/workbench/useDockLayout.ts'", resolveDir: frontend },
  bundle: true, write: false, format: 'esm', platform: 'node',
  loader: { '.png': 'dataurl' },
  plugins: [{ name: 'vue-test', setup(builder) {
    builder.onResolve({ filter: /^element-plus$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/element-plus/es/index.mjs')).href, external: true }))
    builder.onResolve({ filter: /^vue$/ }, () => ({ path: vueURL, external: true }))
    // Host-renderer tests replace DOM registration; contextMenu.test.ts covers the real touch recognizer.
    builder.onLoad({ filter: /contextMenuDirective\.ts$/ }, () => ({ contents: `export const contextMenuDirective = { mounted(n,b) { n.props.onContextmenu=b.value }, updated(n,b) { n.props.onContextmenu=b.value } }`, loader: 'ts' }))
    builder.onLoad({ filter: /\.vue$/ }, async ({ path: filename }) => {
      const { descriptor, errors } = parse(await readFile(filename, 'utf8'), { filename })
      assert.deepEqual(errors, [])
      return { contents: compileScript(descriptor, { id: filename, inlineTemplate: true }).content, loader: 'ts' }
    })
  } }],
})
const { Workspace, useDockLayout } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)

test('tool state and mounted instance survive moves, region hiding, switching, resizing and reset', async () => {
  globalThis.window = new EventTarget()
  window.innerWidth = 640
  window.innerHeight = 480
  const storage = new Map()
  globalThis.localStorage = { getItem: k => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, v) }
  globalThis.ResizeObserver = class { observe() {} disconnect() {} }
  globalThis.requestAnimationFrame = () => 0
  globalThis.cancelAnimationFrame = () => {}
  globalThis.HTMLElement = class { static [Symbol.hasInstance](value) { return !!value?.props } }
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => '' })
  const node = (type, text = '') => ({ type, text, props: {}, children: [], parent: null, style: {},
    focus() {}, querySelector() { return all(this).find(n => n.type === 'button') },
    getBoundingClientRect() { return { width: 160, height: 146 } },
  })
  const root = node('root')
  function all(n = root) { return [n, ...n.children.flatMap(child => all(child))] }
  const renderer = createRenderer({
    createElement: type => node(type), createText: text => node('#text', text), createComment: text => node('#comment', text),
    setText: (n, text) => { n.text = text }, setElementText: (n, text) => { n.text = text; n.children = [] },
    parentNode: n => n.parent, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null,
    querySelector: selector => selector === 'body' ? root : all().find(n => `#${n.props.id}` === selector),
    patchProp: (n, key, old, value) => { n.props[key] = value },
    insert(n, parent, anchor = null) {
      if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1)
      n.parent = parent
      const index = anchor ? parent.children.indexOf(anchor) : -1
      parent.children.splice(index < 0 ? parent.children.length : index, 0, n)
    },
    remove(n) { if (n.parent) n.parent.children.splice(n.parent.children.indexOf(n), 1); n.parent = null },
  })
  const tools = [
    { id: 'toc', title: '目录', icon: 'document', position: 'left', open: true },
    { id: 'search', title: '搜索', icon: 'search', position: 'left' },
    { id: 'info', title: '信息', icon: 'info', position: 'left' },
  ]
  let mounts = 0, unmounts = 0, dock
  const mobileTools = ref(false)
  const Search = defineComponent({ setup() {
    const query = ref('')
    onMounted(() => mounts++)
    onUnmounted(() => unmounts++)
    return () => h('input', { 'aria-label': '测试搜索词', value: query.value, onInput: e => { query.value = e.target.value } })
  } })
  const App = defineComponent({ setup() {
    dock = useDockLayout('test-dock', tools)
    return () => h(Workspace, { dock, mobileTools: mobileTools.value }, { default: () => h('article', '正文'), toc: () => h('div', '目录内容'), 'toc-title': () => h('a', '#42'), search: () => h(Search), info: () => h('div', '信息内容'), 'info-actions': () => h('button', { 'aria-label': '刷新信息' }, '刷新') })
  } })
  const app = renderer.createApp(App)
  app.directive('context-menu', {
    mounted(n, binding) { n.props.onContextmenu = binding.value },
    updated(n, binding) { n.props.onContextmenu = binding.value },
  })
  app.mount(root)
  await nextTick()
  assert.equal(mounts, 0, 'closed tools load lazily')
  // A resource title replaces the visible tool name; the host owns its tooltip.
  const titled = all().find(n => n.type === 'span' && n.props.class === 'dock-tool-title')
  assert.equal(titled.props.title, undefined)
  assert.ok(all(titled).some(n => n.type === 'a' && n.text === '#42'))
  assert.ok(!titled.parent.children.some(n => n.type === 'strong'), 'no visible "目录" heading next to the slot')
  const searchButton = all().find(n => n.type === 'button' && n.props['aria-label'] === '搜索')
  searchButton.props.onClick({ ctrlKey: true })
  await nextTick()
  assert.equal(mounts, 1)
  const input = all().find(n => n.type === 'input')
  input.props.onInput({ target: { value: '保留的搜索词' } })
  await nextTick()
  for (const position of ['right', 'bottom', 'left']) {
    dock.move('search', position)
    await nextTick()
    assert.equal(input.props.value, '保留的搜索词')
    assert.ok(input.parent.parent.parent.props.id.endsWith(position))
    assert.equal(mounts, 1)
    assert.equal(unmounts, 0)
    const panel = input.parent.parent
    const heading = panel.children.find(n => n.type === 'header')
    assert.equal(Boolean(heading), position !== 'bottom', 'bottom uses one named tab strip instead of a duplicate heading')
  }
  dock.move('search', 'bottom')
  dock.move('info', 'bottom')
  await nextTick()
  const infoPane = all().find(n => n.props['data-dock-tool'] === 'info')
  assert.equal(all(infoPane).some(n => n.type === 'strong'), false, 'bottom actions must not restore a duplicate title')
  assert.ok(all(infoPane).some(n => n.props['aria-label'] === '刷新信息'), 'bottom actions remain available')
  dock.toggleRegion('bottom')
  await nextTick()
  assert.equal(dock.visible('search'), false)
  dock.open('search')
  dock.resize('bottom', 320)
  dock.close('search')
  await nextTick()
  dock.open('search')
  await nextTick()
  assert.equal(input.props.value, '保留的搜索词')
  assert.equal(mounts, 1)
  assert.equal(JSON.parse(storage.get('test-dock')).regions.bottom.size, 320)
  // Three simultaneous tools, then remove the first: surviving panels occupy contiguous tracks.
  for (const side of ['left', 'right', 'bottom']) {
    for (const id of ['toc', 'search', 'info']) dock.move(id, side)
    await nextTick()
    const titledPane = all().find(n => n.props['data-dock-tool'] === 'toc')
    assert.ok(all(titledPane).some(n => n.type === 'a' && n.text === '#42'), 'resource titles survive every dock position')
    assert.equal(dock.state.value.regions[side].active.length, 3)
    const click = (title, ctrlKey = false) => all().find(n => n.type === 'button' && n.props['aria-label'] === title).props.onClick({ ctrlKey })
    click('目录', true)
    await nextTick()
    assert.equal(dock.visible('toc'), false)
    assert.equal(dock.visible('search'), true)
    assert.equal(dock.visible('info'), true)
    const panel = input.parent.parent
    const axis = side === 'bottom' ? 'gridTemplateColumns' : 'gridTemplateRows'
    assert.equal(panel.parent.props.style[axis], 'minmax(0, 1fr) minmax(0, 1fr)')
    assert.equal(panel.props.style[side === 'bottom' ? 'gridColumn' : 'gridRow'], 1)
    assert.notEqual(panel.style.display, 'none')
    dock.split(side, 'search', 'info', .7)
    await nextTick()
    assert.equal(dock.state.value.regions[side].weights.search, 1.4)
    assert.ok(Math.abs(dock.state.value.regions[side].weights.info - .6) < 1e-10)
    // A surviving fractional track must fill the region, including restored small weights.
    dock.close('search')
    await nextTick()
    assert.equal(panel.parent.props.style[axis], 'minmax(0, 1fr)')
    dock.open('search')
    dock.state.value.regions[side].weights.search = .2
    dock.state.value.regions[side].weights.info = .3
    await nextTick()
    assert.equal(panel.parent.props.style[axis], 'minmax(0, 0.8fr) minmax(0, 1.2fr)')
    dock.state.value.regions[side].weights.search = 1.4
    dock.state.value.regions[side].weights.info = .6
    dock.split(side, 'search', 'info', .5)
    click('搜索')
    await nextTick()
    assert.deepEqual(dock.state.value.regions[side].active, ['search'])
    click('搜索')
    await nextTick()
    assert.deepEqual(dock.state.value.regions[side].active, [])
    click('搜索', true)
    await nextTick()
    assert.equal(input.props.value, '保留的搜索词')
  }
  // The move menu cascades beside the parent; it must not insert destinations inline.
  const tocButton = all().find(n => n.type === 'button' && n.props['aria-label'] === '目录')
  tocButton.props.onContextmenu({ currentTarget: tocButton, clientX: 600, clientY: 430, preventDefault() {}, stopPropagation() {} })
  await nextTick()
  const menu = all().find(n => n.props.class === 'dock-tool-menu')
  const moveButton = menu.children.find(n => n.type === 'button' && n.props['aria-haspopup'] === 'menu')
  assert.equal(moveButton.props['aria-expanded'], false)
  moveButton.props.onMouseenter()
  await nextTick()
  const submenu = all(menu).find(n => String(n.props.class).includes('dock-move-submenu'))
  assert.ok(String(submenu.props.class).includes('opens-left'), 'near the right edge the submenu opens to the left')
  const choices = submenu.children.filter(n => n.type === 'button')
  assert.deepEqual(choices.map(n => n.text), ['左侧', '右侧'], 'current bottom position is excluded')
  choices[0].props.onClick()
  await nextTick()
  assert.equal(dock.position('toc'), 'left')
  assert.equal(all().some(n => n.props.class === 'dock-tool-menu'), false)
  const rail = all().find(n => n.type === 'nav' && n.props['aria-label'] === '左侧工具栏')
  rail.props.onContextmenu({ currentTarget: rail, clientX: 20, clientY: 470, preventDefault() {}, stopPropagation() {} })
  await nextTick()
  await nextTick()
  assert.equal(all().some(n => n.props.class === 'dock-tool-menu'), false, 'toolbar background does not open a layout menu')
  dock.reset()
  await nextTick()
  assert.equal(dock.visible('toc'), true)
  assert.equal(dock.position('search'), 'left')
  assert.equal(input.props.value, '保留的搜索词')
  // Mobile tools use one overlay without overwriting the saved desktop layout or remounting inputs.
  dock.open('search')
  await nextTick()
  const desktopLayout = storage.get('test-dock')
  mobileTools.value = undefined
  await nextTick()
  const overlay = () => all().find(n => n.props.class === 'mobile-tool-overlay')
  const mobileSearchButton = () => all().find(n => n.props['data-mobile-tool'] === 'search')
  assert.equal(overlay().style.display, 'none', 'mobile starts with the full content area')
  assert.ok(all().some(n => n.props['aria-label'] === '工作台工具'), 'mobile adaptation is enabled by default')
  mobileSearchButton().props.onClick()
  await nextTick()
  assert.notEqual(overlay().style.display, 'none')
  assert.equal(input.props.value, '保留的搜索词')
  assert.equal(storage.get('test-dock'), desktopLayout, 'touch selection does not change desktop layout')
  assert.equal(all().find(n => n.props.inert === true)?.type, 'section', 'covered content cannot receive keyboard input')
  all().find(n => n.props['aria-label'] === '关闭工具').props.onClick()
  await nextTick()
  assert.equal(overlay().style.display, 'none')
  dock.open('search')
  await nextTick()
  assert.notEqual(overlay().style.display, 'none', 'an already-open desktop tool can still summon the mobile panel')
  all().find(n => n.props.class === 'mobile-tool-backdrop').props.onClick()
  await nextTick()
  assert.equal(overlay().style.display, 'none', 'backdrop returns to content')
  mobileSearchButton().props.onClick()
  await nextTick()
  mobileSearchButton().props.onClick()
  await nextTick()
  assert.equal(overlay().style.display, 'none', 'pressing the selected tool closes it')
  mobileTools.value = false
  await nextTick()
  assert.equal(storage.get('test-dock'), desktopLayout)
  assert.equal(input.props.value, '保留的搜索词')
  assert.equal(mounts, 1)
  assert.equal(unmounts, 0)
  mobileTools.value = undefined
  await nextTick()
  dock.open('search')
  await nextTick()
  dock.close('search')
  await nextTick()
  assert.equal(overlay().style.display, 'none', 'business close commands also dismiss the mobile panel')
  app.unmount()
  assert.equal(unmounts, 1)
})
