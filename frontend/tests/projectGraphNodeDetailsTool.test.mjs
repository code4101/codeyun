import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'http://localhost/' })
for (const key of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node']) globalThis[key] = dom.window[key]
const { createApp, h, ref, nextTick: vueTick } = await import('vue')
const { act } = await import('react')
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const nextTick = () => act(async () => { await vueTick() })
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
// The linked panel mock reports capabilities asynchronously, like a real document load.
const mocks = {
  plate: `import {forwardRef,useImperativeHandle,useRef} from 'react'; export const typed={focuses:0};
    export const PlateEditor=forwardRef((p,ref)=>{
      const current=useRef(p); current.current=p;
      useImperativeHandle(ref,()=>{typed.type=s=>current.current.onScopedChange(current.current.contentKey,
        JSON.stringify({schema:'codeyun.plate',version:1,value:[{type:'p',children:[{text:s}]}]}));
        return {flush:async()=>{}, focus:()=>{typed.focuses++}}},[]);
      return null;
    });`,
  linked: `import {forwardRef,useImperativeHandle,useEffect} from 'react'; export const control={role:'editor',focuses:0};
    export const NoteDocumentEditor=forwardRef((p,ref)=>{
      useImperativeHandle(ref,()=>({flush:async()=>true,focus:()=>{control.focuses++;return true},dispose:()=>{}}),[]);
      useEffect(()=>{p.onState(null,false); if(!p.documentRef)return;const id=p.documentRef;
        const timer=setTimeout(()=>{const note={id,created_at:1,updated_at:2};
          p.onState(note,control.role==='editor'); p.onLoaded(note,id);
        },20);return()=>clearTimeout(timer);
      },[p.documentRef]);return null;
    });`,
}
const compiled = await build({
  stdin: { contents: `export {default as Tool} from './tests/fixtures/VueGraphNodeDetailsHarness.ts'; export {control} from 'linked-mock'; export {typed} from 'plate-mock';`, resolveDir: frontend },
  bundle: true, write: false, format: 'esm', platform: 'node', loader: { '.css': 'empty' },
  plugins: [{ name: 'details-test', setup(builder) {
    builder.onResolve({ filter: /^vue$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/vue/index.mjs')).href, external: true }))
    builder.onResolve({ filter: /^(react|react-dom\/client)$/ }, args => ({
      path: pathToFileURL(path.join(frontend, 'node_modules', args.path === 'react' ? 'react/index.js' : 'react-dom/client.js')).href, external: true,
    }))
    builder.onResolve({ filter: /(?:\/PlateEditor|^plate-mock)$/ }, () => ({ namespace: 'mock', path: 'plate' }))
    builder.onResolve({ filter: /(?:\/NoteDocumentEditor|^linked-mock)$/ }, () => ({ namespace: 'mock', path: 'linked' }))
    builder.onResolve({ filter: /^@\// }, args => ({ path: path.join(frontend, 'src', args.path.slice(2)) + (path.extname(args.path) ? '' : '.ts') }))
    builder.onLoad({ filter: /.*/, namespace: 'mock' }, args => ({ contents: mocks[args.path], resolveDir: frontend, loader: 'ts' }))
  } }],
})
const { Tool, control, typed } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const wait = ms => act(async () => { await new Promise(resolve => setTimeout(resolve, ms)) })
const reference = id => [{ type: 'codeyun-document-ref', resource: 'note', id, children: [{ text: '' }] }]

function mountTool() {
  const node = ref({ id: 'n1', title: 'N', value: [] }), tool = ref(), requests = [], readOnly = ref(false)
  const app = createApp({ setup: () => () => h(Tool, { ref: tool, node: node.value, readOnly: readOnly.value, onDocument: (...args) => requests.push(args) }) })
  act(() => app.mount('#app'))
  return { app, node, tool, requests, readOnly }
}

for (const [role, expected] of [['editor', true], ['viewer', false]]) {
  test(`creating a blank body opens the same node's new document ${expected ? 'in edit mode' : 'read-only for a viewer'}`, async () => {
    control.role = role
    control.focuses = 0
    const { app, node, tool, requests } = mountTool()
    await nextTick()
    assert.equal(tool.value.canEdit, true, 'a blank node can start its document')
    await tool.value.toggleMode()
    assert.deepEqual(requests, [['n1', 'create', undefined]], 'first edit creates an independent document, not an inline body')
    // The ordinary editor reopens: a transient empty selection, then the same node with its reference.
    node.value = null; await nextTick()
    node.value = { id: 'n1', title: 'N', value: reference('42') }; await nextTick()
    await wait(60); await nextTick()
    assert.equal(tool.value.editing, expected)
    // The public focus contract retries while the async linked editor mounts.
    for (let attempt = 0; expected && !control.focuses && attempt < 10; attempt++) await wait(25)
    assert.equal(control.focuses > 0, expected, 'handoff focuses an editable document only')
    assert.equal(tool.value.times.updatedAt, 2, 'header times come from the document, not the node')
    app.unmount()
  })
}

const pane = () => document.querySelector('#app')

test('canvas idle warming boots the runtime even before a node is selected', async () => {
  const previous = typed.type
  const app = createApp({ setup: () => () => h(Tool, { node: null, warmEditor: true }) })
  app.mount('#app'); await nextTick()
  assert.notEqual(typed.type, previous)
  app.unmount()
})

test('a blank node warms the local editor before edit or allocation and reuses it', async () => {
  globalThis.localStorage = dom.window.localStorage; localStorage.clear()
  let created = 0
  const host = { graphId: 'warm', create: async () => { created++; return '42' }, save: async () => {} }
  const node = ref({ id: 'warm1', title: 'N', value: [] }), tool = ref()
  const app = createApp({ setup: () => () => h(Tool, { ref: tool, node: node.value, pendingHost: host }) })
  app.mount('#app'); await nextTick()
  const warmedType = typed.type
  typed.focuses = 0
  assert.equal(typeof warmedType, 'function', 'runtime mounted while still reading')
  assert.equal(tool.value.editing, false)
  await tool.value.toggleMode(); await nextTick()
  assert.equal(typed.type, warmedType, 'edit reuses the warmed editor')
  assert.ok(typed.focuses > 0, 'ordinary entry focuses the body through the editor contract')
  assert.equal(created, 0); assert.equal(localStorage.length, 0)
  app.unmount(); localStorage.clear()
})

test('a blank node reads as an empty pane with no body actions and creates nothing', async () => {
  control.role = 'editor'
  const { app, node, tool, requests } = mountTool()
  await nextTick(); await wait(30)
  assert.equal(tool.value.editing, false)
  assert.equal(pane().querySelectorAll('button').length, 0, 'no new/link/detach body buttons')
  assert.equal(pane().querySelector('.document-start'), null)
  assert.doesNotMatch(pane().textContent, /暂无正文|新建正文|关联已有文档|解除关联|选择一个对象/)
  node.value = { id: 'n2', title: 'M', value: [] }; await nextTick(); await wait(30)
  assert.deepEqual(requests, [], 'reading or reselecting a blank node never creates a document')
  app.unmount()
})

test('switching nodes while creation is pending does not edit the other node', async () => {
  control.role = 'editor'
  const { app, node, tool, requests } = mountTool()
  await nextTick()
  await tool.value.toggleMode()
  assert.deepEqual(requests, [['n1', 'create', undefined]])
  node.value = { id: 'n2', title: 'M', value: reference('7') }; await nextTick()
  await wait(60); await nextTick()
  assert.equal(tool.value.documentId, '7')
  assert.equal(tool.value.editing, false, 'the pending edit intent belongs to n1 only')
  // n1's creation resolves later; reselecting it reads rather than resuming a stale intent.
  node.value = { id: 'n1', title: 'N', value: reference('42') }; await nextTick()
  await wait(60); await nextTick()
  assert.equal(tool.value.editing, false)
  assert.equal(requests.length, 1)
  app.unmount()
})

test('an unresolved import keeps its explanation but offers no manual reference actions', async () => {
  const { app, node, tool, requests } = mountTool()
  node.value = { id: 'n1', title: 'N', value: [{ type: 'codeyun-document-ref', resource: 'note', unresolved: true, originId: '99', children: [{ text: '' }] }] }
  await nextTick()
  assert.match(pane().querySelector('[role=status]').textContent, /未能恢复（原文档 #99）/)
  assert.equal(pane().querySelectorAll('button').length, 0)
  assert.equal(tool.value.canEdit, false)
  await tool.value.toggleMode()
  assert.deepEqual(requests, [], 'the missing original reference is never replaced silently')
  app.unmount()
})

test('a legacy inline body still offers promotion to an independent document', async () => {
  const { app, node, tool, requests } = mountTool()
  node.value = { id: 'n1', title: 'N', value: [{ type: 'p', children: [{ text: 'old' }] }] }
  await nextTick()
  // Promotion lives in the pane header (GraphWorkspace #details-title); the body adds no extra row.
  assert.equal(pane().querySelectorAll('button').length, 0)
  assert.equal(tool.value.canPromote, true)
  tool.value.promote()
  assert.deepEqual(requests, [['n1', 'promote', undefined]])
  app.unmount()
})

test('the shared note editor is a lazy chunk, so the graph request never waits for it', async () => {
  const source = await readFile(path.join(frontend, 'src/plugins/modules/project-graph/NodeDetailsPanel.tsx'), 'utf8')
  assert.doesNotMatch(source, /^import .*NoteDocumentEditor/m, 'no static import of the editor chain')
  assert.match(source, /lazy\(\(\) => import\('@\/features\/notes\/components\/NoteDocumentEditor'\)/)
})

test('with a pending host the first edit is immediate and only a failure shows text', async () => {
  globalThis.localStorage = dom.window.localStorage; localStorage.clear(); control.role = 'editor'
  let fail = true, created = 0
  const host = { graphId: 'g', create: async () => { created++; if (fail) { fail = false; throw new Error('offline') } return '42' }, save: async () => {} }
  const node = ref({ id: 'n1', title: 'N', value: [] }), tool = ref(), requests = []
  const app = createApp({ setup: () => () => h(Tool, { ref: tool, node: node.value, pendingHost: host, onDocument: (...args) => requests.push(args) }) })
  app.mount('#app'); await nextTick()
  await tool.value.toggleMode()
  assert.equal(tool.value.editing, true, 'editable before the document exists')
  assert.deepEqual(requests, [], 'no blocking workspace request')
  await wait(10); await nextTick()
  assert.equal(created, 0, 'entering edit mode alone creates nothing')
  typed.type(''); await wait(10)
  assert.equal(created, 0, 'the editor normalising an empty body is not an edit')
  typed.type('a'); await wait(10); await nextTick()
  assert.match(pane().textContent, /未保存 · 重试/)
  pane().querySelector('.pending-failed button').click(); await wait(10); await nextTick()
  assert.equal(created, 2); assert.doesNotMatch(pane().textContent, /未保存|保存中|创建/)
  app.unmount(); localStorage.clear()
})

test('the optimistic body stays in edit mode before and after its document id arrives', async () => {
  globalThis.localStorage = dom.window.localStorage; localStorage.clear(); control.role = 'editor'
  let release
  const allocated = new Promise(resolve => { release = resolve })
  const node = ref({ id: 'n1', title: 'N', value: [] }), tool = ref(), saves = []
  const host = { graphId: 'g', create: async () => { await allocated; node.value = { id: 'n1', title: 'N', value: reference('42') }; return '42' },
    save: async (id, value) => { saves.push(id) } }
  const app = createApp({ setup: () => () => h(Tool, { ref: tool, node: node.value, pendingHost: host }) })
  app.mount('#app'); await nextTick()
  await tool.value.toggleMode()
  assert.equal(tool.value.editing, true, 'editable while the id is being allocated')
  assert.equal(tool.value.documentId, null)
  await nextTick()
  typed.type('a'); await nextTick()
  release(); await wait(5); await nextTick()
  assert.equal(tool.value.editing, true, 'still editing right after the id arrives')
  assert.equal(tool.value.documentId, '42')
  await wait(60); await nextTick()
  assert.equal(tool.value.editing, true, 'still editing once the linked editor has loaded')
  assert.doesNotMatch(pane().textContent, /未保存/)
  app.unmount(); localStorage.clear()
})

test('linked permissions are scoped to the loaded document and the current graph role', async () => {
  control.role = 'editor'
  const { app, node, tool, readOnly } = mountTool()
  try {
    node.value = { id: 'n1', value: reference('42') }; await nextTick()
    await wait(40)
    assert.equal(tool.value.canEdit, true)
    await tool.value.toggleMode()
    readOnly.value = true; await nextTick()
    assert.equal(tool.value.canEdit, false)
    assert.equal(tool.value.editing, false)
    assert.match(pane().textContent, /导图只读，正文不可编辑/)
    control.role = 'viewer'
    readOnly.value = false
    node.value = { id: 'n2', value: reference('99') }; await nextTick()
    assert.equal(tool.value.canEdit, false, 'the previous document cannot authorize a new selection')
    await wait(40)
    assert.match(pane().textContent, /正文未授权编辑/)
  } finally {
    await act(async () => { app.unmount() })
  }
})

test('double-clicking a readable body enters edit mode; a viewer stays in reading mode', async () => {
  for (const [role, expected] of [['editor', true], ['viewer', false]]) {
    control.role = role
    const { app, node, tool } = mountTool()
    node.value = { id: 'n1', title: 'N', value: reference('42') }; await nextTick()
    await wait(60); await nextTick()
    assert.equal(tool.value.editing, false, 'a linked body opens in reading mode')
    pane().querySelector('.node-details').dispatchEvent(new dom.window.MouseEvent('dblclick', { bubbles: true }))
    await nextTick()
    assert.equal(tool.value.editing, expected)
    app.unmount()
  }
})

test('a double-click inside the body editor iframe (events never reach the host) enters edit mode', async () => {
  for (const [role, expected] of [['editor', true], ['viewer', false]]) {
    control.role = role
    const { app, node, tool } = mountTool()
    node.value = { id: 'n1', title: 'N', value: reference('42') }; await nextTick()
    await wait(60); await nextTick()
    const frame = dom.window.document.createElement('iframe')
    pane().querySelector('.node-details').appendChild(frame)
    frame.dispatchEvent(new dom.window.Event('load'))
    const inner = frame.contentDocument
    inner.body.innerHTML = '<p>正文</p>'
    inner.querySelector('p').dispatchEvent(new frame.contentWindow.MouseEvent('dblclick', { bubbles: true }))
    await nextTick()
    assert.equal(tool.value.editing, expected)
    app.unmount()
  }
})

test('entering and leaving edit mode on a blank node without typing writes nothing', async () => {
  globalThis.localStorage = dom.window.localStorage; localStorage.clear(); control.role = 'editor'
  let created = 0
  const host = { graphId: 'g', create: async () => { created++; return '42' }, save: async () => {} }
  const node = ref({ id: 'n1', title: 'N', value: [] }), tool = ref()
  const app = createApp({ setup: () => () => h(Tool, { ref: tool, node: node.value, pendingHost: host }) })
  app.mount('#app'); await nextTick()
  await tool.value.toggleMode(); await wait(10)
  assert.equal(tool.value.editing, true)
  await tool.value.toggleMode(); await wait(10); await nextTick()
  assert.equal(tool.value.editing, false)
  node.value = { id: 'n2', title: 'M', value: [] }; await nextTick()
  node.value = { id: 'n1', title: 'N', value: [] }; await nextTick()
  assert.equal(tool.value.editing, false, 'reselecting starts in reading mode again')
  assert.equal(created, 0); assert.equal(localStorage.length, 0)
  assert.doesNotMatch(pane().textContent, /未保存/)
  app.unmount()
})
