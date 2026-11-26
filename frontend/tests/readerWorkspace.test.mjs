import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test, { afterEach, beforeEach } from 'node:test'
import { build } from 'esbuild'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'http://localhost/' })
for (const key of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'history', 'location', 'localStorage']) globalThis[key] = dom.window[key]
globalThis.ResizeObserver = class { observe() {} disconnect() {} }
globalThis.requestAnimationFrame = () => 0
globalThis.cancelAnimationFrame = () => {}
dom.window.HTMLElement.prototype.scrollIntoView = function () {}
const { nextTick } = await import('vue')
const { act: reactAct, createElement } = await import('react')
const { createRoot } = await import('react-dom/client')
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const resolvePackage = createRequire(import.meta.url).resolve
const mocks = {
  api: `export const mock = { states: new Map(), user: 1, fail: false, calls: [], mounts: 0, unmounts: 0 };
    export default {async get(url,options){mock.calls.push({url}); if(mock.get) return mock.get(url,options); throw new Error('workspace GET must not be used')},
      async post(url,tab){mock.calls.push({url,tab}); if(mock.fail) throw new Error('offline');
        if(url !== '/reader-workspace/resources') throw new Error('workspace POST must not be used');
        if(mock.waitForIdentity) await mock.waitForIdentity;
        return {data:{...tab,publicId:tab.kind==='pdf'?Number(tab.id):100}}}};`,
  user: `import {inject,ref,onScopeDispose} from 'vue'; export const accountSessionKey=Symbol('account');
    export function useUserStore(){const account=inject(accountSessionKey); const user=ref(account.getSnapshot().user);
      onScopeDispose(account.subscribe(()=>{user.value=account.getSnapshot().user}));return {get user(){return user.value}}}`,
  trackedWorkspace: `import {mock} from 'api'; import {createReaderWorkspace as create} from './src/standard/library/library/createReaderWorkspace.ts';
    export function createReaderWorkspace(account){return mock.workspace=create(account)}`,
  element: `import {defineComponent,h,ref} from 'vue'; export const ElDialog=defineComponent({props:['modelValue'],emits:['update:modelValue'],setup(p,{slots,emit}){const once=ref(false);return()=>{if(p.modelValue)once.value=true;return h('div',{style:{display:p.modelValue?'':'none'}},once.value?[slots.header?.(),slots.default?.(),h('button',{'data-close-dialog':'',onClick:()=>emit('update:modelValue',false)},'close')]:[])}}}); export const ElMenu=ElDialog, ElMenuItem=ElDialog, ElSubMenu=ElDialog;`,
  shelf: `import {h} from 'vue'; export default {render:()=>h('input',{'data-shelf-search':'',placeholder:'搜索图书'})}`,
  pdf: `import {createElement,useLayoutEffect} from 'react';
    import {mock} from 'api';
    import {ReaderDockLayout} from './src/standard/library/library/ReaderDockLayout.tsx';
    export function PdfReader({environment,dock}) {
      useLayoutEffect(()=>{mock.mounts++; return()=>mock.unmounts++},[]);
      return createElement(ReaderDockLayout,{...dock,renderTool:()=>null,renderTitle:()=>null,renderActions:()=>null},
        createElement('input',{'data-book':environment.documentId}));
    }`,
  skill: `import {createElement,use} from 'react';
    import {mock} from 'api';
    import {ReaderDockLayout} from './src/standard/library/library/ReaderDockLayout.tsx';
    const ready=new Promise(resolve=>{mock.resolveReader=resolve});
    export function SkillBookReader({dock}) {
      use(ready);
      return createElement(ReaderDockLayout,{...dock,renderTool:()=>null,renderTitle:()=>null,renderActions:()=>null},
        createElement('input',{'data-book':'cold'}));
    }`,
  ebook: `import {createElement,useLayoutEffect} from 'react';
    import {mock} from 'api';
    import {ReaderDockLayout} from './src/standard/library/library/ReaderDockLayout.tsx';
    export function EbookReader({bookId,dock}) {
      useLayoutEffect(()=>{mock.mounts++;return()=>mock.unmounts++},[]);
      return createElement(ReaderDockLayout,{...dock,renderTool:id=>id==='toc'?createElement('span',null,bookId):null,
        renderTitle:()=>null,renderActions:()=>null},createElement('input',{'data-book':bookId}));
    }`,
}
const compiled = await build({
  stdin: { contents: `export {ReaderWorkspace as Workspace} from './src/standard/library/library/ReaderWorkspace.tsx'; export {createReaderWorkspace} from './src/standard/library/library/createReaderWorkspace.ts'; export {mock} from 'api';`, resolveDir: frontend },
  bundle: true, write: false, format: 'esm', platform: 'node',
  loader: { '.png': 'dataurl' },
  plugins: [{ name: 'workspace-test', setup(builder) {
    builder.onResolve({ filter: /^(vue|pinia)$/ }, args => ({ path: pathToFileURL(path.join(frontend, args.path === 'vue' ? 'node_modules/vue/index.mjs' : 'node_modules/pinia/dist/pinia.mjs')).href, external: true }))
    builder.onResolve({ filter: /^(react|react-dom(?:\/client)?|vue-router)$/ }, args => ({ path: pathToFileURL(resolvePackage(args.path)).href, external: true }))
    builder.onResolve({ filter: /^(api|@\/api|@\/store\/userStore|element-plus)$/ }, args => ({ namespace: 'mock', path: ({ api:'api', '@/api':'api', '@/store/userStore':'user', 'element-plus':'element' })[args.path] }))
    builder.onResolve({ filter: /^\.\/createReaderWorkspace$/ }, args => args.importer.endsWith('ReaderWorkspace.tsx')
      ? { namespace: 'mock', path: 'trackedWorkspace' } : undefined)
    builder.onResolve({ filter: /BookshelfView\.vue$/ }, () => ({ namespace: 'mock', path: 'shelf' }))
    builder.onResolve({ filter: /\/resource-view\/PdfReader$/ }, () => ({ namespace: 'mock', path: 'pdf' }))
    builder.onResolve({ filter: /^\.\/SkillBookReader$/ }, () => ({ namespace: 'mock', path: 'skill' }))
    builder.onResolve({ filter: /^\.\/EbookReader$/ }, () => ({ namespace: 'mock', path: 'ebook' }))
    builder.onResolve({ filter: /\.css$/ }, args => ({ path: args.path, namespace: 'css' }))
    builder.onResolve({ filter: /^@\// }, args => {
      const base = path.join(frontend, 'src', args.path.slice(2))
      if (path.extname(base)) return { path: base }
      const resolved = [`${base}.ts`, `${base}.tsx`].find(existsSync)
      return resolved ? { path: resolved } : undefined
    })
    builder.onResolve({ filter: /^@lingnet\// }, args => ({ path: path.resolve(frontend, '../../lingnet/lingnet/web', args.path.slice(9)) + (path.extname(args.path) ? '' : '.ts') }))
    builder.onResolve({ filter: /^element-plus\/.*\/style\/css$/ }, args => ({ path: args.path, namespace: 'css' }))
    builder.onLoad({ filter: /.*/, namespace: 'css' }, () => ({ contents: '' }))
    builder.onLoad({ filter: /.*/, namespace: 'mock' }, args => ({ contents: mocks[args.path], resolveDir: frontend, loader: 'ts' }))
    builder.onLoad({ filter: /\.vue$/ }, async ({ path: filename }) => {
      const { descriptor, errors } = parse(await readFile(filename, 'utf8'), { filename })
      assert.deepEqual(errors, [])
      return { contents: compileScript(descriptor, { id: filename, inlineTemplate: true }).content, loader: 'ts' }
    })
  } }],
})
const { Workspace, createReaderWorkspace, mock } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
async function act(callback) {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  try { await reactAct(callback) }
  finally { globalThis.IS_REACT_ACT_ENVIRONMENT = false }
}
const settle = () => act(async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() })

let unmountWorkspace
const controllers = []
function standaloneWorkspace(account = fakeAccount()) {
  const workspace = createReaderWorkspace(account)
  controllers.push(workspace)
  return workspace
}
afterEach(() => {
  unmountWorkspace?.()
  unmountWorkspace = undefined
  for (const controller of controllers.splice(0)) controller.dispose()
})

function fakeAccount(owner = 1) {
  let generation = 0
  const listeners = new Set()
  const identity = owner => ({ token: owner === 'guest' ? null : 'test', user: typeof owner === 'number' ? { id: owner } : null })
  let state = identity(owner)
  function setOwner(next, newSession = false) {
    if (newSession) generation++
    state = identity(next)
    for (const listener of listeners) listener()
  }
  return {
    subscribe(listener) { listeners.add(listener); return () => listeners.delete(listener) },
    getGeneration: () => generation,
    getSnapshot: () => state,
    setOwner,
  }
}

async function mountWorkspace(account = fakeAccount()) {
  const root = createRoot(document.getElementById('app'))
  let mounted = true
  unmountWorkspace = () => { if (mounted) { root.unmount(); mounted = false } }
  const navigation = { replace() {}, push() {}, resolve: target => target }
  async function setUi(ui, query = {}) {
    query = { ui, ...query }
    const route = { path: '/reader', fullPath: `/reader?${new URLSearchParams(query)}`, query, params: {}, hash: '' }
    await act(async () => root.render(createElement(Workspace, { account, route, navigation })))
    await settle()
  }
  await setUi('1')
  const container = document.getElementById('app')
  assert.ok(container.querySelector('.workspace-menu'), container.textContent)
  return { workspace: mock.workspace, setUi, unmount: unmountWorkspace }
}

async function menuCommand(menu, command, submenu) {
  document.querySelector(`[data-menu="${menu}"] > button`).click()
  await settle()
  if (submenu) {
    document.querySelector(`[data-menu="${submenu}"] > button`).click()
    await settle()
  }
  const button = document.querySelector(`[data-command="${command}"]`)
  assert.ok(button, command)
  button.click()
  await settle()
}

beforeEach(() => { localStorage.clear(); mock.calls.length = 0; mock.mounts = 0; mock.unmounts = 0; mock.fail = false; mock.waitForIdentity = undefined; mock.get = undefined })
const savedWorkspace = (owner = 1) => JSON.parse(localStorage.getItem(`codeyun.reader-workspace:${owner}`))

test('library entry retains the active reader or settings and defaults to shelf only for empty workspaces', async () => {
  localStorage.setItem('codeyun.reader-workspace:1', JSON.stringify({version:1,tabs:[{kind:'ebook',id:'last'}],active:'ebook:last',shelfOpen:false,shelfActive:false}))
  const store = standaloneWorkspace()
  store.enterLibrary()
  assert.equal(store.getSnapshot().shelfOpen, true, 'library always offers a way back to its shelf')
  assert.equal(store.getSnapshot().shelfActive, false)
  assert.equal(store.getSnapshot().state.active, 'ebook:last')
  store.openSettings()
  const account = fakeAccount()
  const restored = standaloneWorkspace(account)
  restored.enterLibrary()
  assert.equal(restored.getSnapshot().settingsActive, true)
  restored.openShelf()
  assert.equal(restored.getSnapshot().shelfActive, true, 'explicit shelf action still switches tabs')
  account.setOwner(2)
  assert.equal(restored.getSnapshot().shelfActive, true, 'empty account starts on shelf')
})

test('library entry while identity is pending waits for the saved account tab', () => {
  localStorage.setItem('codeyun.reader-workspace:1', JSON.stringify({version:1,tabs:[{kind:'ebook',id:'last'}],active:'ebook:last'}))
  const account = fakeAccount('pending')
  const store = standaloneWorkspace(account)
  store.enterLibrary()
  account.setOwner(1)
  assert.equal(store.getSnapshot().state.active, 'ebook:last')
  assert.equal(store.getSnapshot().shelfActive, false)
  assert.equal(localStorage.getItem('codeyun.reader-workspace:guest'), null)
})

test('workspace preserves reader instances across tab switches and hiding, restores local tabs and isolates accounts', async () => {
  const app = await mountWorkspace()
  const { workspace } = app
  await workspace.open({kind:'ebook',id:'a',title:'A'})
  await settle()
  const input = document.querySelector('[data-book="a"]')
  assert.ok(input)
  const savedLayout=JSON.stringify(workspace.dock.getSnapshot().layout)
  await app.setUi('0')
  assert.equal(document.querySelector('.workspace-menu').hidden, true)
  assert.equal(document.querySelector('.dock-region').hidden, true)
  assert.equal(document.querySelector('[data-book="a"]'),input)
  await app.setUi('1')
  assert.equal(JSON.stringify(workspace.dock.getSnapshot().layout),savedLayout)
  assert.equal(document.querySelector('[data-book="a"]'),input)
  const windowMenu = document.querySelector('[data-menu="window"]')
  assert.equal(windowMenu.querySelector('[data-command^="tool:"]'), null, 'tools are controlled by the activity bar')
  assert.equal(windowMenu.querySelector('[data-command="close-tools"]'), null)
  const opened = []
  window.open = (...args) => opened.push(args)
  await menuCommand('window', 'open-standalone')
  assert.deepEqual(opened, [['/reader?id=100&ui=1', '_blank', 'noopener,noreferrer']])
  assert.equal(workspace.getSnapshot().state.active, 'ebook:a')
  assert.equal(document.querySelector('[data-menu="view"]'), null)
  const wasVisible = workspace.dock.getSnapshot().layout.regions.left.visible
  await menuCommand('window', 'layout:region:left', 'layout-regions')
  assert.equal(workspace.dock.getSnapshot().layout.regions.left.visible, !wasVisible)
  workspace.dock.move('toc', 'bottom')
  await menuCommand('window', 'layout:reset')
  assert.equal(workspace.dock.getSnapshot().layout.regions.left.visible, true)
  assert.ok(workspace.dock.getSnapshot().layout.regions.left.tools.includes('toc'))
  const center = input.closest('main.reader-content')
  const tabs = center.querySelector('[role="tablist"]')
  assert.ok(tabs, 'book tabs belong to the central reading column')
  assert.ok(center.firstElementChild.contains(tabs), 'tabs precede reading content')
  assert.equal(tabs.closest('.dock-region'), null, 'tabs never occupy the tool regions')
  input.value = 'A 的搜索状态'
  input.dispatchEvent(new dom.window.Event('input', {bubbles:true}))
  await workspace.open({kind:'pdf',id:'910001',title:'B'})
  await settle()
  assert.equal(mock.mounts, 2)
  assert.ok(document.querySelector('[data-book="910001"]').closest('main.reader-content').querySelector('[role="tablist"]'))
  assert.equal(mock.unmounts, 0)
  await workspace.open({kind:'ebook',id:'a'})
  await settle()
  assert.equal(document.querySelector('[data-book="a"]'), input)
  assert.equal(input.value, 'A 的搜索状态')
  assert.equal(workspace.getSnapshot().state.tabs.length, 2)
  await workspace.open({kind:'ebook',id:'c',title:'C'})
  await settle()
  assert.deepEqual(workspace.getSnapshot().state.tabs.map(tab=>tab.id), ['a','910001','c'])
  assert.equal(workspace.getSnapshot().state.active,'ebook:c')
  assert.equal(mock.unmounts,0)
  workspace.dock.resize('left', 380)
  await new Promise(resolve=>setTimeout(resolve,250))
  assert.equal(savedWorkspace().layout.regions.left.size,380)
  await workspace.command({action:'close',key:'pdf:910001'})
  await settle()
  assert.equal(mock.unmounts,1)
  mock.fail=true
  await workspace.open({kind:'ebook',id:'d'})
  assert.equal(workspace.getSnapshot().state.active, 'ebook:d')
  assert.equal(document.querySelector('.workspace-error'), null)
  mock.fail=false
  assert.equal(mock.calls.every(call => call.url === '/reader-workspace/resources'), true)
  assert.equal(workspace.getSnapshot().state.active,'ebook:d')
  assert.equal(savedWorkspace().active, 'ebook:d')
  app.unmount()

  const account = fakeAccount()
  const restored = standaloneWorkspace(account)
  assert.deepEqual(restored.getSnapshot().state.tabs.map(tab=>tab.id),['a','c','d'])
  assert.equal(restored.dock.getSnapshot().layout.regions.left.size,380)
  mock.user=2
  account.setOwner(2)
  await settle()
  assert.deepEqual(restored.getSnapshot().state.tabs,[])
  await restored.open({kind:'ebook',id:'other'})
  assert.deepEqual(restored.getSnapshot().state.tabs.map(tab=>tab.id),['other'])
  assert.deepEqual(savedWorkspace().tabs.map(tab=>tab.id),['a','c','d'])
})


test('idle readers unload after thirty minutes while their tabs remain available', async t => {
  t.mock.timers.enable({ apis: ['Date', 'setInterval'], now: 1000 })
  mock.states.clear()
  mock.user = 1
  mock.fail = false
  const mountedApp = await mountWorkspace()
  t.after(() => mountedApp.unmount())
  const { workspace: store } = mountedApp
  await store.open({kind:'ebook',id:'idle-a',title:'A'})
  await settle()
  const original = document.querySelector('[data-book="idle-a"]')
  await store.open({kind:'ebook',id:'idle-b',title:'B'})
  await settle()
  t.mock.timers.tick(29 * 60 * 1000)
  await settle()
  assert.equal(document.querySelector('[data-book="idle-a"]'), original)
  t.mock.timers.tick(60 * 1000)
  await settle()
  assert.equal(document.querySelector('[data-book="idle-a"]'), null)
  assert.ok(document.querySelector('[data-book="idle-b"]'), 'active reader is never evicted')
  assert.deepEqual(store.getSnapshot().state.tabs.map(tab => tab.id), ['idle-a', 'idle-b'])
  await store.open({kind:'ebook',id:'idle-a'})
  await settle()
  assert.ok(document.querySelector('[data-book="idle-a"]'))
  assert.notEqual(document.querySelector('[data-book="idle-a"]'), original)
  t.mock.timers.tick(30 * 60 * 1000)
  await settle()
  assert.equal(document.querySelectorAll('[data-book]').length, 1)
  assert.equal(store.getSnapshot().state.tabs.length, 2)
  assert.equal(document.querySelector('[data-book="idle-b"]'), null)
})


test('offline tabs, order, titles and layout survive reload without workspace network requests', async () => {
  mock.fail = true
  const store = standaloneWorkspace()
  await store.open({kind:'ebook',id:'offline-a',readingMode:'paginated'})
  await store.open({kind:'ebook',id:'offline-b'})
  await store.open({kind:'ebook',id:'offline-a',title:'A'})
  assert.equal(store.getSnapshot().state.tabs.length, 2)
  assert.equal(store.getSnapshot().state.tabs[0].readingMode, 'paginated')
  await store.command({action:'move',key:'ebook:offline-b',before:'ebook:offline-a'})
  await store.command({action:'title',key:'ebook:offline-b',title:'B'})
  await store.command({action:'close',key:'ebook:offline-a'})
  await store.command({action:'title',key:'ebook:offline-a',title:'late'})
  store.dock.resize('left',420)
  assert.deepEqual(savedWorkspace().tabs.map(tab => tab.id), ['offline-b'])
  assert.equal(savedWorkspace().active, 'ebook:offline-b')
  const restored = standaloneWorkspace()
  assert.deepEqual(restored.getSnapshot().state.tabs.map(tab => tab.id), ['offline-b'])
  assert.equal(restored.getSnapshot().state.tabs[0].title, 'B')
  assert.equal(restored.dock.getSnapshot().layout.regions.left.size, 420)
  window.dispatchEvent(new dom.window.Event('online'))
  window.dispatchEvent(new dom.window.Event('focus'))
  assert.ok(mock.calls.every(call => call.url === '/reader-workspace/resources'))
  // 另一个浏览器没有此 localStorage：不会从服务器取回任何打开标签。
  localStorage.clear()
  assert.deepEqual(standaloneWorkspace().getSnapshot().state.tabs, [])
})


test('bookshelf is a singleton functional tab and preserves browsing while switching books', async () => {
  mock.states.clear(); mock.calls.length = 0; mock.user = 1; mock.fail = false
  const app = await mountWorkspace()
  try {
    const { workspace: store } = app
    store.openShelf(); store.openShelf()
    await settle(); await settle()
    assert.equal(document.querySelectorAll('.workspace-shelf').length, 1)
    const search = document.querySelector('[data-shelf-search]')
    assert.ok(search)
    search.value = '资本论'
    await store.open({kind:'ebook',id:'from-shelf',title:'资本论'})
    await settle()
    assert.equal(store.getSnapshot().shelfActive, false)
    assert.equal(document.querySelector('.workspace-shelf').style.display, 'none')
    assert.ok(document.querySelector('[data-book="from-shelf"]'))
    store.dock.move('toc', 'right'); store.dock.open('toc'); store.dock.resize('right', 350)
    await settle()
    const host = document.querySelector('[data-book="from-shelf"]').closest('.reader-tab-host')
    const tool = host.querySelector('[data-dock-tool="toc"]')
    const layoutBefore = host.querySelector('.dock-workspace').getAttribute('style')
    const toolParent = tool.parentElement
    await store.activateTab('view:bookshelf'); await settle()
    assert.equal(host.querySelector('[data-dock-tool="toc"]'), tool, 'tool instance survives switching to the shelf')
    assert.equal(tool.parentElement, toolParent, 'tool remains in the same region')
    assert.notEqual(tool.style.display, 'none')
    assert.equal(host.querySelector('.dock-workspace').getAttribute('style'), layoutBefore)
    assert.equal(search.closest('.reader-tab-host'), host, 'shelf occupies the existing central region')
    assert.equal(document.querySelector('[data-shelf-search]'), search)
    assert.equal(search.value, '资本论')
    assert.equal(document.querySelector('[data-book="from-shelf"]').closest('.reader-document-content').style.display, 'none')
    assert.notEqual(document.querySelector('[data-book="from-shelf"]').closest('.reader-tab-host').style.display, 'none')
    assert.equal(mock.calls.some(c => c.tab?.kind === 'bookshelf' || c.key === 'view:bookshelf'), false)
    await store.open({kind:'ebook',id:'another-book',title:'另一本书'}); await settle()
    await store.activateTab('view:bookshelf'); await settle()
    assert.equal(document.querySelector('[data-shelf-search]'), search, 'moving between reader layouts preserves the shelf instance')
    assert.equal(search.closest('.reader-tab-host'), document.querySelector('[data-book="another-book"]').closest('.reader-tab-host'))
    await store.closeTab('ebook:another-book'); await settle()
    assert.equal(search.closest('.reader-tab-host'), host, 'closing the current resource rehomes the shelf safely')

    await store.closeTab('view:bookshelf'); await settle()
    assert.equal(store.getSnapshot().shelfActive, false)
    assert.equal(document.querySelector('.workspace-shelf'), null)
    store.openShelf()
    await store.activateTab('ebook:from-shelf')
    await store.closeTab('ebook:from-shelf'); await settle()
    assert.equal(store.getSnapshot().shelfActive, true, 'closing the last book returns to the open shelf')
    assert.ok(document.querySelector('[data-shelf-search]').closest('.reader-functional-content'))
  } finally { app.unmount() }
})


test('cold reader load retains themed dock and tabs until the module is ready', async () => {
  mock.states.clear(); mock.user = 1; mock.fail = false
  const app = await mountWorkspace()
  try {
    const { workspace: store } = app
    await store.open({kind:'skill',id:'cold',title:'延迟加载'})
    await settle()
    const host = document.querySelector('.reader-tab-host')
    assert.ok(host.closest('.library-reader-theme-dialog'))
    assert.ok(host.querySelector('.dock-workspace'))
    assert.ok(host.querySelector('[role="tablist"]'))
    assert.equal(host.querySelector('[role="status"]').textContent.trim(), '正在加载阅读器…')
    mock.resolveReader(); await settle(); await settle()
    assert.equal(host.querySelector('[role="status"]'), null)
    assert.ok(host.querySelector('[data-book="cold"]'))
    assert.ok(host.querySelector('[role="tablist"]'))
  } finally { app.unmount() }
})


test('settings opens as a central functional tab from the menu and closes cleanly', async () => {
  mock.states.clear(); mock.user = 1; mock.fail = false
  const app = await mountWorkspace()
  try {
    const { workspace: store } = app
    await store.open({kind:'ebook',id:'s1',title:'S1'})
    await settle()
    assert.equal(store.getSnapshot().settingsActive, false)
    await menuCommand('settings', 'open-settings')
    assert.equal(store.getSnapshot().settingsActive, true)
    const selected = document.querySelector('[role="tab"][aria-selected="true"]')
    assert.equal(selected.textContent.trim(), '设置')
    const settings = document.querySelector('[data-book="s1"]').closest('.dock-workspace').querySelector('.reader-settings-content')
    assert.equal(settings.style.display, '')
    assert.equal(settings.querySelector('select').options.length, 4)
    assert.equal(document.querySelector('[data-book="s1"]').closest('.reader-document-content').style.display, 'none')
    await store.activateTab('ebook:s1'); await settle()
    assert.equal(store.getSnapshot().settingsActive, false)
    assert.equal(document.querySelector('[data-book="s1"]').closest('.reader-document-content').style.display, '')
    await store.activateTab('view:settings'); await settle()
    assert.equal(store.getSnapshot().settingsActive, true)
    await store.closeTab('view:settings'); await settle()
    assert.equal(store.getSnapshot().settingsOpen, false)
    assert.equal(store.getSnapshot().settingsActive, false)
    assert.equal(document.querySelector('[role="tab"][aria-selected="true"]').textContent.trim(), 'S1')
  } finally { app.unmount() }
})


test('functional tabs restore locally and account switching restores each account and guest separately', async () => {
  const store = standaloneWorkspace()
  await store.open({kind:'ebook',id:'account-one'})
  store.openShelf()
  const account = fakeAccount()
  const restored = standaloneWorkspace(account)
  assert.equal(restored.getSnapshot().shelfOpen, true)
  assert.equal(restored.getSnapshot().shelfActive, true)
  account.setOwner(2)
  assert.deepEqual(restored.getSnapshot().state.tabs, [])
  assert.equal(restored.getSnapshot().shelfOpen, false)
  await restored.open({kind:'ebook',id:'account-two'})
  account.setOwner('guest')
  await restored.open({kind:'pdf',id:'42'})
  assert.deepEqual(savedWorkspace('guest').tabs.map(tab => tab.id), ['42'])
  account.setOwner(1)
  assert.deepEqual(restored.getSnapshot().state.tabs.map(tab => tab.id), ['account-one'])
  assert.equal(restored.getSnapshot().shelfActive, true)
})

test('switching accounts remounts the shelf and restores that account’s dock', async () => {
  const account = fakeAccount()
  const { workspace } = await mountWorkspace(account)
  workspace.openShelf()
  workspace.dock.move('toc', 'bottom')
  workspace.dock.open('toc')
  await settle()
  const previous = document.querySelector('[data-shelf-search]')
  assert.ok(previous)
  previous.value = 'previous account search'
  localStorage.setItem('codeyun.reader-workspace:2', JSON.stringify({ version: 1, shelfOpen: true, shelfActive: true }))

  await act(async () => { account.setOwner(2, true) })
  await settle()
  const current = document.querySelector('[data-shelf-search]')
  assert.ok(current)
  assert.notEqual(current, previous)
  assert.equal(current.value, '')
  assert.equal(workspace.dock.getSnapshot().request, null)
  assert.ok(workspace.dock.getSnapshot().layout.regions.left.tools.includes('toc'))
  assert.ok(savedWorkspace().layout.regions.bottom.tools.includes('toc'))
})

test('malformed local data is repaired without loading server tabs', async () => {
  localStorage.setItem('codeyun.reader-workspace:1', '{bad json')
  assert.deepEqual(standaloneWorkspace().getSnapshot().state.tabs, [])
  localStorage.setItem('codeyun.reader-workspace:1', JSON.stringify({version:1,tabs:[null,{kind:'unknown',id:'a'},{kind:'ebook',id:'a'},{kind:'ebook',id:'a'}],active:'missing',layout:[]}))
  const store = standaloneWorkspace()
  assert.deepEqual(store.getSnapshot().state.tabs, [{kind:'ebook',id:'a'}])
  assert.equal(store.getSnapshot().state.active, 'ebook:a')
  assert.ok(store.getSnapshot().state.layout.regions.left.tools.includes('toc'))
  assert.equal(mock.calls.length, 0)
})

test('late resource numbering cannot reopen closed tabs or leak into another account', async () => {
  const account = fakeAccount()
  const store = standaloneWorkspace(account)
  let finish
  mock.waitForIdentity = new Promise(resolve => { finish = resolve })
  const opening = store.open({kind:'ebook',id:'slow'})
  await settle()
  await store.closeTab('ebook:slow')
  finish(); await opening
  assert.deepEqual(store.getSnapshot().state.tabs, [])
  mock.waitForIdentity = new Promise(resolve => { finish = resolve })
  const switching = store.open({kind:'ebook',id:'slow'})
  await settle()
  account.setOwner(2)
  finish(); await switching
  assert.deepEqual(store.getSnapshot().state.tabs, [])
  assert.equal(savedWorkspace().tabs[0].publicId, undefined)
})

test('a reader deep link opened before identity loads ignores the previous session response', async () => {
  const account = fakeAccount('pending')
  const app = await mountWorkspace(account)
  const { workspace: store } = app
  const requests = []
  mock.get = (url, { signal }) => new Promise(resolve => requests.push({ url, signal, resolve }))
  await app.setUi('1', { id: '42' })
  assert.equal(requests.length, 1)
  assert.equal(requests[0].url, '/reader-workspace/resources/42')
  await act(async () => {
    account.setOwner(2, true)
  })
  assert.equal(requests.length, 2)
  assert.equal(requests[0].signal.aborted, true)
  requests[0].resolve({ data: { kind: 'ebook', id: 'previous-account', publicId: 42 } })
  await settle()
  assert.deepEqual(store.getSnapshot().state.tabs, [])
  assert.equal(document.querySelector('[data-book="previous-account"]'), null)
  requests[1].resolve({ data: { kind: 'ebook', id: 'current-account', publicId: 42 } })
  await settle()
  assert.deepEqual(store.getSnapshot().state.tabs.map(tab => tab.id), ['current-account'])
  assert.ok(document.querySelector('[data-book="current-account"]'))
})


test('opening before account identity loads merges into that account without writing guest storage', async () => {
  localStorage.setItem('codeyun.reader-workspace:1', JSON.stringify({version:1,tabs:[{kind:'ebook',id:'saved'}],active:'ebook:saved'}))
  const account = fakeAccount('pending')
  const store = standaloneWorkspace(account)
  await store.open({kind:'ebook',id:'early'})
  assert.equal(localStorage.getItem('codeyun.reader-workspace:guest'), null)
  assert.equal(mock.calls.length, 0)
  account.setOwner(1)
  await settle()
  assert.deepEqual(store.getSnapshot().state.tabs.map(tab => tab.id), ['saved','early'])
  assert.equal(savedWorkspace().active, 'ebook:early')
  assert.equal(savedWorkspace().tabs[1].publicId, 100)
})

test('unavailable browser storage leaves the current workspace usable', async t => {
  t.mock.method(dom.window.Storage.prototype, 'setItem', () => { throw new Error('quota exceeded') })
  const store = standaloneWorkspace()
  await store.open({kind:'ebook',id:'memory'})
  store.dock.resize('left',390)
  assert.equal(store.getSnapshot().state.active, 'ebook:memory')
  assert.equal(store.dock.getSnapshot().layout.regions.left.size,390)
  await store.closeTab('ebook:memory')
  assert.deepEqual(store.getSnapshot().state.tabs, [])
})
