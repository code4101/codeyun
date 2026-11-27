import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'http://localhost/' })
// Native browsers reflect this boolean property; JSDOM otherwise renders inert="false".
if (!('inert' in dom.window.HTMLElement.prototype)) {
  Object.defineProperty(dom.window.HTMLElement.prototype, 'inert', {
    get() { return this.hasAttribute('inert') },
    set(value) { this.toggleAttribute('inert', Boolean(value)) },
  })
}
for (const key of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'location', 'localStorage']) globalThis[key] = dom.window[key]
globalThis.ResizeObserver = class { observe() {} disconnect() {} }
globalThis.requestAnimationFrame = () => 0
globalThis.cancelAnimationFrame = () => {}
dom.window.HTMLElement.prototype.scrollIntoView = function () {}
const { createElement: h } = await import('react')
const { createRoot } = await import('react-dom/client')
const require = createRequire(import.meta.url)
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const mocks = {
  notes: `export const updateNoteDoc=async()=>({});`,
  access: 'export const NoteDocAccessDialog = () => null;',
  share: 'export const GraphShareDialog = () => null;',
  details: 'export const NodeDetailsPanel = () => null;',
  noteEditor: 'export const NoteDocumentEditor = () => null;',
  queue: 'export const AgentTaskQueue = () => null;',
  menu: 'export const GraphMenu = props => { globalThis.graphFixtureMenu = props; return null; };',
  storage: `export const docs=[{id:'a',title:'Alpha',folderId:'nested',bytes:new Uint8Array(),revision:1},{id:'b',title:'Beta',bytes:new Uint8Array(),revision:1}]; export const browserGraphStorage={}; export const listBrowserGraphDocuments=async()=>docs; export const listGraphFolders=async()=>[{id:'parent',title:'Parent',parentId:''},{id:'nested',title:'Nested',parentId:'parent'},{id:'empty',title:'Empty',parentId:''}]; export const changeGraphLibrary=async action=>{Object.assign(docs.find(doc=>doc.id===action.id),action)}; export const portableCalls={count:0}; export const listCalls={count:0}; export const nodeDocumentCalls=[]; export const createGraphLibrary=()=>({ownerId:1,nodeDocument:async(...args)=>{nodeDocumentCalls.push(args);return {documentId:"9"}},portable:async()=>{portableCalls.count++;return {bytes:new Uint8Array([1]),unavailable:0}},storage:browserGraphStorage,change:changeGraphLibrary,migrateBrowser:async()=>{},list:async()=>(listCalls.count++,{documents:docs.map(doc=>({...doc})),folders:await listGraphFolders()})});`,
  editor: `
    import {createElement as h} from 'react';
    export const control={fail:false,flushes:0,downloads:0,command:null,presented:true,hold:null};
    export function ProjectGraphCanvas({controller}) {
      control.command=value=>controller.emit('command',value);
      control.saved=value=>controller.emit('saved',value);
      return h('div',{'data-editor':controller.id},'canvas');
    }
    function flush() {
      control.flushes++;
      return Promise.resolve(control.hold).then(()=>{if(control.fail)throw new Error('save failed')});
    }
    export function createGraphCanvasController(props, emit) {
      return { id: props.documentId, emit, update(){}, dispose(){}, handle: {
        isPresented:()=>control.presented, setReference(){}, refreshMenu(){}, executeMenu(){}, focusNode(){}, focusAuxiliary(){}, closeAuxiliary(){},
        flush, flushBeforeLeave:()=>control.presented ? flush() : Promise.resolve(), exportDocument(){control.downloads++},
      }};
    }
  `,
}
const compiled = await build({
  jsx:'automatic', loader:{'.png':'dataurl'},
  stdin:{contents:`export { default as Page } from './src/plugins/modules/project-graph/GraphWorkspace';
    export { GalleryTool } from './src/plugins/modules/project-graph/GalleryTool';
    export { TodoPanel } from './src/plugins/modules/project-graph/TodoPanel';
    export { control } from 'editor-mock';
    export { portableCalls, docs, listCalls } from './storage';`,resolveDir:frontend},
  bundle:true,write:false,format:'esm',platform:'node',
  alias: { '@': path.join(frontend, 'src'), '@lingnet': path.resolve(frontend, '../../lingnet/lingnet/web') },
  plugins:[{name:'graph-test',setup(builder){
    builder.onResolve({filter:/^react(?:-dom)?(?:\/.*)?$/}, args=>({path:pathToFileURL(require.resolve(args.path)).href,external:true}))
    builder.onResolve({filter:/^(?:editor-mock|\.\/(?:ProjectGraphCanvas|graphCanvasController))$/},()=>({namespace:'mock',path:'editor'}))
    builder.onResolve({filter:/\/NodeDetailsPanel$/},()=>({namespace:'mock',path:'details'}))
    builder.onResolve({filter:/\/NoteDocumentEditor$/},()=>({namespace:'mock',path:'noteEditor'}))
    builder.onResolve({filter:/\/NoteDocAccessDialog$/},()=>({namespace:'mock',path:'access'}))
    builder.onResolve({filter:/\.\/GraphShareDialog$/},()=>({namespace:'mock',path:'share'}))
    builder.onResolve({filter:/\/AgentTaskQueue$/},()=>({namespace:'mock',path:'queue'}))
    builder.onResolve({filter:/^\.\/GraphMenu$/},()=>({namespace:'mock',path:'menu'}))
    builder.onResolve({filter:/^\.\/storage$/},()=>({namespace:'mock',path:'storage'}))
    builder.onResolve({filter:/^@\/api\/noteDocuments$/},()=>({namespace:'mock',path:'notes'}))
    builder.onResolve({filter:/\.css$/},args=>({path:args.path,namespace:'css'}))
    builder.onLoad({filter:/.*/,namespace:'css'},args=>({contents:args.path.endsWith('.module.css')?'export default {}':''}))
    builder.onLoad({filter:/.*/,namespace:'mock'},args=>({contents:mocks[args.path],resolveDir:frontend,loader:'ts'}))
  }}]
})
globalThis.URL.createObjectURL=()=>'blob:test'; globalThis.URL.revokeObjectURL=()=>{}
const {Page, GalleryTool, TodoPanel, control, portableCalls, docs, listCalls} =
  await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const settle = async () => { await new Promise(resolve=>setTimeout(resolve,0)); await new Promise(resolve=>setTimeout(resolve,0)) }
const locationPath = '/notes/project-graph'
function graphLocation(query, hash='#canvas') {
  const search = new URLSearchParams(query).toString()
  return { query, hash, path: locationPath, fullPath: locationPath + (search ? '?' + search : '') + hash, params: {} }
}
let routeState = graphLocation({doc:'a'})
let workspaceRoot, navigationGuard
const route = {
  get query() { return routeState.query },
  set query(query) { routeState = graphLocation(query); renderWorkspace() },
}
const replace = url => {
  const target = new URL(url, location.href)
  routeState = graphLocation(Object.fromEntries(target.searchParams), target.hash)
  renderWorkspace()
}
const navigation = { resolve: path => path, replace, replaceCurrent: (_from, path) => replace(path),
  beforeLeave(guard) { navigationGuard = guard; return () => { navigationGuard = undefined } } }
const account = { getGeneration: () => 0, subscribe: () => () => {} }
function renderWorkspace() { workspaceRoot?.render(h(Page,{ account, navigation, route: routeState })) }
function mountWorkspace() {
  workspaceRoot = createRoot(document.querySelector('#app'))
  renderWorkspace()
  return { unmount() { workspaceRoot.unmount(); workspaceRoot = undefined } }
}
async function rendered(selector) {
 for(let attempt=0;attempt<20;attempt++){
  const element=document.querySelector(selector)
  if(element)return element
  await settle()
 }
 return null
}

test('PG restores the last active tab, including settings, while explicit links take priority', async () => {
 localStorage.clear(); control.fail=false
 localStorage.setItem('codeyun.project-graph.tabs:1', JSON.stringify(['a','view:journal','journal:2026-09-29','removed-daily-id','b']))
 route.query={}
 let app=mountWorkspace(); await settle(); await settle()
 assert.deepEqual(JSON.parse(localStorage.getItem('codeyun.project-graph.tabs:1')),['a','b'],'obsolete daily tabs are discarded')
 const beta=[...document.querySelectorAll('[role="tab"]')].find(el=>el.textContent.includes('Beta'))
 beta.click(); await settle(); await settle()
 assert.equal(JSON.parse(localStorage.getItem('codeyun.project-graph.selection:1')).document,'b')
 app.unmount(); route.query={}
 app=mountWorkspace(); await settle(); await settle()
 assert.ok(document.querySelector('[data-editor="b"]'))
 control.command('settings'); await settle(); app.unmount(); route.query={}
 app=mountWorkspace(); await settle(); await settle()
 assert.equal(document.querySelector('[role="tab"][aria-selected="true"]').textContent.trim(),'设置')
 app.unmount(); route.query={doc:'a'}
 app=mountWorkspace(); await settle(); await settle()
 assert.ok(document.querySelector('[data-editor="a"]'))
 assert.equal(document.querySelector('[role="tab"][aria-selected="true"]').textContent.trim(),'Alpha.prg')
 app.unmount(); localStorage.clear(); route.query={doc:'a'}
})
test('PG uses shared tools, compact resource tree and editor tabs with save protection',async()=>{
 const app=mountWorkspace();await settle();await settle()
 const findCommand=(items,id)=>{
   for(const item of items){if(item.id===id)return item;const found=findCommand(item.children??[],id);if(found)return found}
 }
 const chrome=()=>globalThis.graphFixtureMenu
 const command=id=>findCommand(chrome().items.find(item=>item.id==='window').children,id)
 const menuHost=document.querySelector('.graph-workspace > .graph-menu-host')
 assert.ok(document.querySelector('[data-react-workbench-dock]'))
 const surface = document.querySelector('[data-react-workbench-dock]')
 assert.equal(surface.previousElementSibling, menuHost, 'menu is outside the whole dock')
 assert.ok(document.querySelector('[data-editor="a"]'))
 const opened=[]
 window.open=(...args)=>opened.push(args)
 assert.ok(command('open-standalone')); chrome().select('open-standalone')
 assert.deepEqual(opened,[['/notes/project-graph?doc=a&ui=1#canvas','_blank','noopener,noreferrer']])
 const canvas = document.querySelector('[data-editor="a"]')
 route.query={...route.query,ui:'0'}; await settle()
 assert.equal(menuHost.hidden,true)
 assert.ok(await rendered('[data-side="left"][hidden]'))
 assert.equal(document.querySelector('[data-editor="a"]'),canvas,'ui changes preserve the editor instance')
 route.query={...route.query,ui:'1'}; await settle()
 assert.equal(menuHost.hidden,false)
 assert.equal(document.querySelector('[data-editor="a"]'),canvas)
 const leftRegion=()=>command('layout:region:left')
 assert.ok(leftRegion().label.includes('✓'))
 chrome().select(leftRegion().id);await settle()
 assert.equal(leftRegion().label.includes('✓'),false)
 chrome().select('layout:reset');await settle()
 assert.ok(leftRegion().label.includes('✓'))
 assert.ok(document.querySelector('main.reader-content [role="tablist"]'))
 assert.ok([...document.querySelectorAll('[role="treeitem"]')].some(el=>el.textContent.includes('Parent / Nested')))
 assert.equal(document.body.textContent.includes('此文件夹还没有'),false)
 const beta=[...document.querySelectorAll('[role="treeitem"]')].find(el=>el.textContent.includes('Beta.prg'))
 beta.click();await settle();await settle()
 assert.ok(document.querySelector('[data-editor="b"]'))
 assert.equal(document.querySelectorAll('[role="tab"]').length,2)
 assert.ok(control.flushes>0)
 control.command('new');await settle()
 assert.ok(document.querySelector('#graph-name'),'menu uses the host new-file dialog')
 ;[...document.querySelectorAll('.dialog-actions button')].find(el=>el.textContent==='取消').click();await settle()
control.command('settings')
assert.ok(await rendered('input[placeholder="搜索配置"]'))
assert.equal(document.querySelectorAll('[role="tab"]').length,3,'settings opens as a central tab')
document.querySelector('[aria-label="关闭 设置"]').click();await settle()
assert.equal(document.querySelectorAll('[role="tab"]').length,2)
// Menu downloads are the portable export (saved PRG + readable document snapshots).
const downloads=portableCalls.count
 control.command('download');await settle()
 assert.equal(portableCalls.count,downloads+1,'menu flushes before downloading')
 control.fail=true
 assert.equal(await navigationGuard('/elsewhere'),false,'navigation protects the same failed save as closing a tab')
 control.command('download');await settle()
 assert.equal(portableCalls.count,downloads+1,'failed save prevents menu export')
 document.querySelector('[aria-label="关闭 Beta.prg"]').click();await settle()
 assert.equal(document.querySelectorAll('[role="tab"]').length,2,'failed save keeps both tab and editor')
 assert.ok(document.querySelector('[data-editor="b"]'))
 control.fail=false
 document.querySelector('[aria-label="关闭 Beta.prg"]').click();await settle();await settle()
 assert.equal(document.querySelectorAll('[role="tab"]').length,1)
 assert.ok(document.querySelector('[data-editor="a"]'))
 assert.equal(document.querySelector('[aria-label="每日记录"]'),null)
 assert.equal(document.querySelector('.journal-navigation'),null)
 app.unmount()
})

test('PG closes loading/failed tabs promptly, never waits on another save, and keeps failed-save drafts', async () => {
 localStorage.clear(); Object.assign(control,{fail:false,presented:false,hold:new Promise(()=>{})})
 docs.push({id:'c',title:'Gamma',bytes:new Uint8Array(),revision:1})
 localStorage.setItem('codeyun.project-graph.tabs:1', JSON.stringify(['a','b','c']))
 route.query={doc:'b'}
 const tabTitles=()=>[...document.querySelectorAll('[role="tab"]')].map(el=>el.textContent.trim())
 const close=name=>document.querySelector(`[aria-label="关闭 ${name}"]`).click()
 let app=mountWorkspace(); await settle(); await settle()
 assert.ok(document.querySelector('[data-editor="b"]'))
 // Unpresented (loading or failed startup) canvas: no boot wait, no frame flush, closes now.
 const flushes=control.flushes
 close('Beta.prg'); await settle(); await settle()
 assert.equal(control.flushes,flushes,'an unpresented canvas is not flushed')
 assert.equal(tabTitles().length,2); assert.ok(document.querySelector('[data-editor="c"]'),'middle active tab selects its right neighbour')
 // A presented canvas with a pending save: an inactive tab still closes immediately.
 control.presented=true; let release; control.hold=new Promise(resolve=>{release=resolve})
 control.command('save'); await settle()
 assert.ok(document.querySelector('.busy'))
 close('Alpha.prg'); await settle()
 assert.deepEqual(tabTitles().map(t=>t.includes('Gamma')),[true],'inactive close does not wait for the save')
 // The active close is queued (not dropped) behind the save, then flushes and closes.
 close('Gamma.prg'); close('Gamma.prg'); await settle()
 assert.equal(tabTitles().length,1)
 control.hold=null; release(); await settle(); await settle(); await settle()
 assert.equal(tabTitles().length,0); assert.equal(document.querySelector('[data-editor]'),null)
 assert.deepEqual(JSON.parse(localStorage.getItem('codeyun.project-graph.tabs:1')),[])
 app.unmount(); route.query={}
 app=mountWorkspace(); await settle(); await settle()
 assert.equal(tabTitles().length,0,'closing the last tab is not undone on reload')
 app.unmount()
 // Real dirty save failure keeps the tab, editor and error.
 localStorage.setItem('codeyun.project-graph.tabs:1', JSON.stringify(['a','b'])); route.query={doc:'a'}; control.fail=true
 app=mountWorkspace(); await settle(); await settle()
 close('Alpha.prg'); await settle(); await settle()
 assert.equal(tabTitles().length,2); assert.ok(document.querySelector('[data-editor="a"]'))
 assert.ok(document.body.textContent.includes('save failed'))
 // A close queued behind other work is frozen to its id: a route change meanwhile never closes the new tab.
 control.fail=false; control.hold=new Promise(resolve=>{release=resolve})
 control.command('save'); await settle()
 close('Alpha.prg'); await settle()
 route.query={doc:'b'}; control.hold=null; release(); await settle(); await settle(); await settle()
 assert.equal(tabTitles().length,1); assert.ok(tabTitles()[0].includes('Beta'),'only the requested tab closed')
 app.unmount(); docs.pop(); route.query={doc:'a'}; localStorage.clear()
})

test('PG switches at once; a presented graph saves in the background and a failure keeps its draft one click away', async () => {
 localStorage.clear(); Object.assign(control,{fail:false,presented:false,hold:new Promise(()=>{})})
 localStorage.setItem('codeyun.project-graph.tabs:1', JSON.stringify(['a','b'])); route.query={doc:'a'}
 const tab=name=>[...document.querySelectorAll('[role="tab"]')].find(el=>el.textContent.includes(name))
 const app=mountWorkspace(); await settle(); await settle()
 assert.ok(document.querySelector('[data-editor="a"]'))
 const flushes=control.flushes
 tab('Beta').click(); await settle(); await settle()
 assert.ok(document.querySelector('[data-editor="b"]'),'unresolved boot/flush never blocks the switch')
 assert.equal(control.flushes,flushes)
 Object.assign(control,{presented:true,hold:null,fail:true})
 tab('Alpha').click(); await settle(); await settle()
 assert.equal(route.query.doc,'a','the next graph shows without waiting for the save')
 const beta=document.querySelector('[data-editor="b"]')
 assert.ok(beta?.closest('.editor-slot').classList.contains('parked'),'the unsaved graph stays loaded (pinned) with its draft')
 assert.ok(document.body.textContent.includes('「Beta」未保存：save failed'))
 const back=[...document.querySelectorAll('button')].find(el=>el.textContent==='切回该图')
 back.click(); await settle(); await settle()
 assert.equal(route.query.doc,'b'); assert.equal(document.querySelector('[data-editor="b"]'),beta,'switching back reuses the editor holding the draft')
 assert.ok(document.body.textContent.includes('save failed')); assert.ok(!document.body.textContent.includes('切回该图'))
 control.fail=false; app.unmount(); route.query={doc:'a'}; localStorage.clear()
})

test('PG saves and node document references never re-fetch the file tree or lock the workspace', async () => {
 localStorage.clear(); control.fail=false; route.query={doc:'a'}
 const app=mountWorkspace(); await settle(); await settle()
 const before=listCalls.count
 control.saved({revision:7,updatedAt:123}); await settle()
 assert.equal(listCalls.count,before,'a save updates its own row in place')
 assert.equal(document.querySelector('[inert]'),null)
 assert.equal(document.body.textContent.includes('选择一个对象，阅读正文。'),false)
 app.unmount(); route.query={doc:'a'}; localStorage.clear()
})

test('PG gallery header operates the React panel and respects its read-only state', async () => {
 const commands=[]
 const props={
  scope:'a',disabled:false,
  state:{groups:[{id:'done',title:'完成'}],items:[],selection:{ids:['n'],title:'Node'},readOnly:false},
 }
 const host={}
 const app=createRoot(document.querySelector('#app'))
 const setControls=value=>{host.gallery=value}
 const render=()=>app.render(h(GalleryTool,{...props,onControls:setControls,onCommand:command=>commands.push(command)}))
 render()
 try {
  const row=await rendered('[aria-label="收纳选中到完成"]')
  assert.ok(row)
  assert.equal(document.querySelector('.fold').getAttribute('aria-expanded'),'false')
  row.click()
  assert.deepEqual(commands,[{action:'store',groupId:'done',selectedIds:['n']}])
  assert.equal(document.querySelector('.fold').getAttribute('aria-expanded'),'false','storing by row preserves folding')
  host.gallery.toggleSearch()
  assert.ok(await rendered('[aria-label="搜索图库子图"]'))
  assert.equal(host.gallery.searchOpen,true)
  props.state={...props.state,readOnly:true}; render()
  assert.ok(await rendered('.gallery-tool .readonly'))
  host.gallery.toggleCreate()
  await settle()
  assert.equal(host.gallery.locked,true)
  assert.equal(document.querySelector('.gallery-tool .inline-form'),null)
 } finally { app.unmount() }
})

test('PG ignores a todo read from a previous graph and protects viewer edits', async () => {
 const props={graphId:'a',readOnly:false}
 const requests=[]
 let resolvePrevious
 const previous=new Promise(resolve=>{resolvePrevious=resolve})
 const row=(id,title)=>({id,title,todo:{status:'todo',device:null,nextTime:null,priority:0}})
 const request=async(id,path,method,body)=>{
  requests.push([id,path,method,body])
  if(path==='/graph')return {nodes:[],edges:[]}
  return id==='a' ? previous : {items:[row('b-todo','Beta todo')]}
 }
 const app=createRoot(document.querySelector('#app'))
 const render=()=>app.render(h(TodoPanel,{...props,request,href:id=>'#'+id,onLocate:()=>{}}))
 render()
 try {
  assert.ok(await rendered('.todo-panel'))
  await settle()
  assert.ok(requests.some(([id,path])=>id==='a' && path.startsWith('/nodes?')))
  props.graphId='b'
  props.readOnly=true; render()
  const status=await rendered('.todo-status')
  assert.ok(status)
  resolvePrevious({items:[row('a-todo','Alpha todo')]})
  await settle()
  assert.equal(document.querySelector('.todo-title').textContent,'Beta todo')
  assert.equal(status.disabled,true)
  assert.equal(document.querySelector('.todo-when').disabled,true)
  assert.ok(requests.every(([, ,method])=>method!=='PATCH'))
 } finally { app.unmount() }
})

test('PG keeps recent presented canvases alive: switching back reuses the same editor, hidden ones are parked', async () => {
 localStorage.clear(); Object.assign(control,{fail:false,presented:true,hold:null})
 localStorage.setItem('codeyun.project-graph.tabs:1', JSON.stringify(['a','b'])); route.query={doc:'a'}
 const lists=listCalls.count
 const tab=name=>[...document.querySelectorAll('[role="tab"]')].find(el=>el.textContent.includes(name))
 const app=mountWorkspace(); await settle(); await settle()
 assert.equal(listCalls.count,lists+1,'opening reads the file list once')
 const alpha=document.querySelector('[data-editor="a"]')
 tab('Beta').click(); await settle(); await settle()
 assert.equal(route.query.doc,'b')
 assert.equal(document.querySelector('[data-editor="a"]'),alpha,'the left canvas stays loaded')
 assert.ok(alpha.closest('.editor-slot').classList.contains('parked'))
 assert.equal(document.querySelector('[data-editor="b"]').closest('.editor-slot').classList.contains('parked'),false)
 tab('Alpha').click(); await settle(); await settle()
 assert.equal(document.querySelector('[data-editor="a"]'),alpha,'switching back shows the same editor without reloading')
 assert.equal(alpha.closest('.editor-slot').classList.contains('parked'),false)
 assert.ok(document.querySelector('[data-editor="b"]').closest('.editor-slot').classList.contains('parked'))
 document.querySelector('[aria-label="关闭 Beta.prg"]').click(); await settle(); await settle()
 assert.equal(document.querySelector('[data-editor="b"]'),null,'closing a tab closes its hidden editor')
 app.unmount(); route.query={doc:'a'}; localStorage.clear()
})
