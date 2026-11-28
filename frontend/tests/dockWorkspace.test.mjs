import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'
import { act, createElement as h, useEffect, useSyncExternalStore } from 'react'

const frontend = new URL('../', import.meta.url)
const compiled = await build({
  stdin: {
    contents: "export { WorkbenchDock } from './src/components/docking/WorkbenchDock.tsx'; export { createWorkbenchDockState } from './src/components/docking/workbenchDockState.ts'",
    resolveDir: fileURLToPath(frontend),
  },
  alias: { '@lingnet': fileURLToPath(new URL('../../lingnet/lingnet/web/', frontend)) },
  loader: { '.module.css': 'empty', '.png': 'dataurl' },
  bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
})
const bundled = { exports: {} }
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(createRequire(import.meta.url), bundled, bundled.exports)
const { WorkbenchDock, createWorkbenchDockState } = bundled.exports

const tools = [
  { id: 'toc', title: '目录', position: 'left', icon: 'document', open: true },
  { id: 'search', title: '搜索', position: 'left', icon: 'search' },
  { id: 'info', title: '信息', position: 'left', icon: 'info' },
]

async function mountDock(t) {
  const dom = new JSDOM('<div id="app"></div>', { url: 'https://dock.test', pretendToBeVisual: true })
  const { window } = dom
  const globals = {
    window, document: window.document, navigator: window.navigator, localStorage: window.localStorage,
    HTMLElement: window.HTMLElement, Node: window.Node, getComputedStyle: window.getComputedStyle.bind(window),
    CSS: { escape: value => value }, innerWidth: 640, innerHeight: 480, IS_REACT_ACT_ENVIRONMENT: true,
  }
  const restore = []
  function install(name, value) {
    const old = Object.getOwnPropertyDescriptor(globalThis, name)
    Object.defineProperty(globalThis, name, { configurable: true, value })
    restore.push(() => old ? Object.defineProperty(globalThis, name, old) : Reflect.deleteProperty(globalThis, name))
  }
  for (const [name, value] of Object.entries(globals)) install(name, value)
  let width = 1200, measure
  install('ResizeObserver', class {
    constructor(callback) { measure = callback }
    observe() {}
    disconnect() {}
  })
  window.HTMLElement.prototype.getBoundingClientRect = function () {
    if (this.matches('[data-react-workbench-dock]')) return new window.DOMRect(0, 0, width, 800)
    if (this.matches('[role="menu"][aria-label="目录工具菜单"]')) return new window.DOMRect(600, 430, 120, 44)
    return new window.DOMRect()
  }
  const { createRoot } = await import('react-dom/client')
  const root = createRoot(document.querySelector('#app'))
  t.after(async () => {
    await act(() => root.unmount())
    dom.window.close()
    restore.reverse().forEach(clean => clean())
  })
  const dock = createWorkbenchDockState('react-dock-test', tools)
  const lifecycle = { mounts: 0, unmounts: 0 }
  function Search() {
    useEffect(() => {
      lifecycle.mounts++
      return () => { lifecycle.unmounts++ }
    }, [])
    return h('input', { 'aria-label': '测试搜索词' })
  }
  function Workspace() {
    const { layout, request } = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
    return h(WorkbenchDock, {
      tools, layout, request, actions: dock, nestedMoveMenu: true,
      header: h('h2', null, '文档'), contentScroll: 'auto',
      renderTool: id => id === 'search' ? h(Search) : h('p', null, id === 'toc' ? '目录内容' : '信息内容'),
      renderTitle: id => id === 'toc' ? h('a', { href: '#42' }, '#42') : null,
      renderActions: id => id === 'info' ? h('button', { 'aria-label': '刷新信息' }, '刷新') : null,
    }, h('article', null, '正文'))
  }
  await act(() => root.render(h(Workspace)))
  const find = selector => document.querySelector(selector)
  const rail = title => find('[data-dock-rail] button[aria-label="' + title + '"]')
  const tool = id => find('[data-dock-tool="' + id + '"]')
  const mouse = (element, type = 'click', data = {}) => act(() => {
    element.dispatchEvent(new window.MouseEvent(type, { bubbles: true, cancelable: true, ...data }))
  })
  const resize = next => act(() => { width = next; measure() })
  return { find, rail, tool, mouse, resize, dock, lifecycle }
}

test('React workbench retains the tool instance, input and layout through desktop moves', async t => {
  const { find, rail, tool, mouse, dock, lifecycle } = await mountDock(t)
  assert.equal(lifecycle.mounts, 0, 'closed tools mount on first use')
  assert.equal(find('.reader-content h2').textContent, '文档')
  assert.equal(find('.reader-content article').parentElement.style.overflow, 'auto')
  assert.equal(tool('toc').querySelector('header a').getAttribute('href'), '#42')
  assert.equal(tool('toc').querySelector('header strong'), null)

  await mouse(rail('搜索'), 'click', { ctrlKey: true })
  assert.equal(lifecycle.mounts, 1)
  const input = tool('search').querySelector('input')
  input.value = '保留的搜索词'
  for (const side of ['right', 'bottom', 'left']) {
    await act(() => dock.move('search', side))
    assert.equal(tool('search').closest('[data-side]').dataset.side, side)
    assert.equal(tool('search').querySelector('input'), input)
    assert.equal(input.value, '保留的搜索词')
    assert.equal(Boolean(tool('search').querySelector('header')), side !== 'bottom')
  }
  await act(() => {
    dock.move('search', 'bottom')
    dock.move('info', 'bottom')
    dock.open('info')
    dock.split('bottom', 'search', 'info', .7)
    dock.resize('bottom', 320)
  })
  assert.equal(JSON.parse(localStorage.getItem('react-dock-test')).regions.bottom.size, 320)
  assert.equal(tool('info').querySelector('header strong'), null)
  assert.ok(tool('info').querySelector('button[aria-label="刷新信息"]'))
  const grid = tool('search').parentElement.parentElement
  const tracks = [...grid.style.gridTemplateColumns.matchAll(/minmax\(0, ([\d.]+)fr\)/g)]
  assert.equal(tracks.length, 2)
  assert.ok(Math.abs(Number(tracks[0][1]) - 1.4) < 1e-10)
  assert.ok(Math.abs(Number(tracks[1][1]) - .6) < 1e-10)
  await act(() => dock.close('info'))
  assert.equal(grid.style.gridTemplateColumns, 'minmax(0, 1fr)')
  await act(() => dock.toggleRegion('bottom'))
  assert.equal(dock.visible('search'), false)
  await act(() => dock.open('search'))
  assert.equal(dock.visible('search'), true)

  await act(() => dock.move('toc', 'bottom'))
  await mouse(rail('目录'), 'contextmenu', { clientX: 600, clientY: 430 })
  const move = find('[role="menu"][aria-label="目录工具菜单"] button[aria-haspopup]')
  assert.equal(move.getAttribute('aria-expanded'), 'false')
  await mouse(move)
  const submenu = find('[role="menu"][aria-label="移动到"]')
  assert.equal(submenu.dataset.opensLeft, 'true')
  assert.deepEqual([...submenu.querySelectorAll('button')].map(button => button.textContent), ['左侧', '右侧'])
  await mouse(submenu.querySelector('button'))
  assert.equal(dock.position('toc'), 'left')
  assert.equal(find('[aria-label="目录工具菜单"]'), null)
  await mouse(find('[data-side="left"] nav'), 'contextmenu')
  assert.equal(find('[role="menu"]'), null, 'toolbar background leaves the layout menu closed')

  await act(() => dock.reset())
  assert.equal(dock.position('search'), 'left')
  assert.equal(dock.visible('toc'), true)
  assert.equal(input.value, '保留的搜索词')
  assert.deepEqual(lifecycle, { mounts: 1, unmounts: 0 })
})

test('React mobile overlay retains the same tool DOM and preserves desktop layout', async t => {
  const { find, tool, mouse, resize, dock, lifecycle } = await mountDock(t)
  await act(() => dock.open('search'))
  const input = tool('search').querySelector('input')
  input.value = '旋转前的搜索词'
  const saved = localStorage.getItem('react-dock-test')
  await resize(390)
  const overlay = find('.mobile-tool-overlay')
  const button = find('[data-mobile-tool="search"]')
  assert.ok(overlay.hidden)
  await mouse(button)
  assert.equal(overlay.hidden, false)
  assert.ok(find('.reader-content > section').hasAttribute('inert'))
  assert.equal(overlay.querySelector('input'), input)
  assert.equal(localStorage.getItem('react-dock-test'), saved)

  await mouse(find('button[aria-label="关闭工具"]'))
  assert.ok(overlay.hidden)
  assert.equal(document.activeElement, button)
  await act(() => dock.open('search'))
  assert.equal(overlay.hidden, false, 'business commands open an already-active tool on mobile')
  await mouse(find('button[aria-label="收起工具"]'))
  assert.ok(overlay.hidden)
  await mouse(button)
  await mouse(button)
  assert.ok(overlay.hidden, 'pressing the same tool closes the overlay')
  await act(() => dock.open('search'))
  await act(() => dock.close('search'))
  assert.ok(overlay.hidden, 'business close dismisses the overlay')
  await resize(1200)
  assert.equal(find('[data-mobile-tool]'), null)
  assert.equal(tool('search').querySelector('input'), input)
  assert.equal(input.value, '旋转前的搜索词')
  assert.deepEqual(lifecycle, { mounts: 1, unmounts: 0 })
})
