import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'http://localhost/' })
for (const key of ['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'Node']) globalThis[key] = dom.window[key]
const { act, createElement } = await import('react')
const { createRoot } = await import('react-dom/client')
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const nextTick = () => act(async () => {})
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
  stdin: { contents: `export {NodeDetailsPanel} from './src/plugins/modules/project-graph/NodeDetailsPanel.tsx'; export {createNodeDetailsController} from './src/plugins/modules/project-graph/nodeDetailsController.ts'; export {control} from 'linked-mock'; export {typed} from 'plate-mock';`, resolveDir: frontend },
  bundle: true, write: false, format: 'esm', platform: 'node', loader: { '.css': 'empty' },
  plugins: [{ name: 'details-test', setup(builder) {
    builder.onResolve({ filter: /^(react|react-dom\/client)$/ }, args => ({
      path: pathToFileURL(path.join(frontend, 'node_modules', args.path === 'react' ? 'react/index.js' : 'react-dom/client.js')).href, external: true,
    }))
    builder.onResolve({ filter: /(?:\/PlateEditor|^plate-mock)$/ }, () => ({ namespace: 'mock', path: 'plate' }))
    builder.onResolve({ filter: /(?:\/NoteDocumentEditor|^linked-mock)$/ }, () => ({ namespace: 'mock', path: 'linked' }))
    builder.onResolve({ filter: /^@\// }, args => ({ path: path.join(frontend, 'src', args.path.slice(2)) + (path.extname(args.path) ? '' : '.ts') }))
    builder.onLoad({ filter: /.*/, namespace: 'mock' }, args => ({ contents: mocks[args.path], resolveDir: frontend, loader: 'ts' }))
  } }],
})
const { NodeDetailsPanel, createNodeDetailsController, control, typed } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const wait = ms => act(async () => { await new Promise(resolve => setTimeout(resolve, ms)) })
const reference = id => [{ type: 'codeyun-document-ref', resource: 'note', id, children: [{ text: '' }] }]

async function mountTool(overrides = {}) {
  let input = { node: { id: 'n1', title: 'N', value: [] }, readOnly: false, pendingHost: undefined, warmEditor: false, ...overrides }
  const requests = []
  const controller = createNodeDetailsController(input, { change() {}, document: (...args) => requests.push(args) })
  const root = createRoot(document.getElementById('app'))
  await act(async () => root.render(createElement(NodeDetailsPanel, { controller })))
  function update(patch) {
    input = { ...input, ...patch }
    controller.update(input)
  }
  return {
    requests, update, state: controller.getSnapshot,
    toggleMode: () => act(async () => { await controller.toggleMode() }),
    promote: () => act(async () => controller.promote()),
    unmount: () => act(async () => { root.unmount(); controller.dispose() }),
  }
}

for (const [role, expected] of [['editor', true], ['viewer', false]]) {
  test(`creating a blank body opens the same node's new document ${expected ? 'in edit mode' : 'read-only for a viewer'}`, async () => {
    control.role = role
    control.focuses = 0
    const { unmount, update, state, requests, toggleMode } = await mountTool()
    await nextTick()
    assert.equal(state().canEdit, true, 'a blank node can start its document')
    await toggleMode()
    assert.deepEqual(requests, [['n1', 'create', undefined]], 'first edit creates an independent document, not an inline body')
    // The ordinary editor reopens: a transient empty selection, then the same node with its reference.
    await act(async () => update({ node: null }))
    await act(async () => update({ node: { id: 'n1', title: 'N', value: reference('42') } }))
    await wait(60); await nextTick()
    assert.equal(state().editing, expected)
    // The public focus contract retries while the async linked editor mounts.
    for (let attempt = 0; expected && !control.focuses && attempt < 10; attempt++) await wait(25)
    assert.equal(control.focuses > 0, expected, 'handoff focuses an editable document only')
    assert.equal(state().times.updatedAt, 2, 'header times come from the document, not the node')
    await unmount()
  })
}

const pane = () => document.querySelector('#app')

test('canvas idle warming boots the runtime even before a node is selected', async () => {
  const previous = typed.type
  const { unmount } = await mountTool({ node: null, warmEditor: true })
  assert.notEqual(typed.type, previous)
  await unmount()
})

test('a blank node warms the local editor before edit or allocation and reuses it', async () => {
  globalThis.localStorage = dom.window.localStorage; localStorage.clear()
  let created = 0
  const host = { graphId: 'warm', create: async () => { created++; return '42' }, save: async () => {} }
  const { unmount, state, toggleMode } = await mountTool({ node: { id: 'warm1', title: 'N', value: [] }, pendingHost: host })
  const warmedType = typed.type
  typed.focuses = 0
  assert.equal(typeof warmedType, 'function', 'runtime mounted while still reading')
  assert.equal(state().editing, false)
  await toggleMode(); await nextTick()
  assert.equal(typed.type, warmedType, 'edit reuses the warmed editor')
  assert.ok(typed.focuses > 0, 'ordinary entry focuses the body through the editor contract')
  assert.equal(created, 0); assert.equal(localStorage.length, 0)
  await unmount(); localStorage.clear()
})

test('a blank node reads as an empty pane with no body actions and creates nothing', async () => {
  control.role = 'editor'
  const { unmount, update, state, requests } = await mountTool()
  await nextTick(); await wait(30)
  assert.equal(state().editing, false)
  assert.equal(pane().querySelectorAll('button').length, 0, 'no new/link/detach body buttons')
  assert.equal(pane().querySelector('.document-start'), null)
  assert.doesNotMatch(pane().textContent, /暂无正文|新建正文|关联已有文档|解除关联|选择一个对象/)
  await act(async () => update({ node: { id: 'n2', title: 'M', value: [] } })); await wait(30)
  assert.deepEqual(requests, [], 'reading or reselecting a blank node never creates a document')
  await unmount()
})

test('switching nodes while creation is pending does not edit the other node', async () => {
  control.role = 'editor'
  const { unmount, update, state, requests, toggleMode } = await mountTool()
  await nextTick()
  await toggleMode()
  assert.deepEqual(requests, [['n1', 'create', undefined]])
  await act(async () => update({ node: { id: 'n2', title: 'M', value: reference('7') } }))
  await wait(60); await nextTick()
  assert.equal(state().documentId, '7')
  assert.equal(state().editing, false, 'the pending edit intent belongs to n1 only')
  // n1's creation resolves later; reselecting it reads rather than resuming a stale intent.
  await act(async () => update({ node: { id: 'n1', title: 'N', value: reference('42') } }))
  await wait(60); await nextTick()
  assert.equal(state().editing, false)
  assert.equal(requests.length, 1)
  await unmount()
})

test('an unresolved import keeps its explanation but offers no manual reference actions', async () => {
  const { unmount, update, state, requests, toggleMode } = await mountTool()
  await act(async () => update({ node: { id: 'n1', title: 'N', value: [{ type: 'codeyun-document-ref', resource: 'note', unresolved: true, originId: '99', children: [{ text: '' }] }] } }))
  assert.match(pane().querySelector('[role=status]').textContent, /未能恢复（原文档 #99）/)
  assert.equal(pane().querySelectorAll('button').length, 0)
  assert.equal(state().canEdit, false)
  await toggleMode()
  assert.deepEqual(requests, [], 'the missing original reference is never replaced silently')
  await unmount()
})

test('a legacy inline body still offers promotion to an independent document', async () => {
  const { unmount, update, state, requests, promote } = await mountTool()
  await act(async () => update({ node: { id: 'n1', title: 'N', value: [{ type: 'p', children: [{ text: 'old' }] }] } }))
  // Promotion lives in the pane header (GraphWorkspace #details-title); the body adds no extra row.
  assert.equal(pane().querySelectorAll('button').length, 0)
  assert.equal(state().canPromote, true)
  await promote()
  assert.deepEqual(requests, [['n1', 'promote', undefined]])
  await unmount()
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
  const { unmount, state, toggleMode, requests } = await mountTool({ pendingHost: host })
  await toggleMode()
  assert.equal(state().editing, true, 'editable before the document exists')
  assert.deepEqual(requests, [], 'no blocking workspace request')
  await wait(10); await nextTick()
  assert.equal(created, 0, 'entering edit mode alone creates nothing')
  await act(async () => typed.type('')); await wait(10)
  assert.equal(created, 0, 'the editor normalising an empty body is not an edit')
  await act(async () => typed.type('a')); await wait(10); await nextTick()
  assert.match(pane().textContent, /未保存 · 重试/)
  await act(async () => pane().querySelector('.pending-failed button').click()); await wait(10); await nextTick()
  assert.equal(created, 2); assert.doesNotMatch(pane().textContent, /未保存|保存中|创建/)
  await unmount(); localStorage.clear()
})

test('the optimistic body stays in edit mode before and after its document id arrives', async () => {
  globalThis.localStorage = dom.window.localStorage; localStorage.clear(); control.role = 'editor'
  let release
  const allocated = new Promise(resolve => { release = resolve })
  let updateInputs
  const saves = []
  const host = { graphId: 'g', create: async () => { await allocated; updateInputs({ node: { id: 'n1', title: 'N', value: reference('42') } }); return '42' },
    save: async (id, value) => { saves.push(id) } }
  const { unmount, state, toggleMode, update } = await mountTool({ pendingHost: host })
  updateInputs = update
  await toggleMode()
  assert.equal(state().editing, true, 'editable while the id is being allocated')
  assert.equal(state().documentId, null)
  await nextTick()
  await act(async () => typed.type('a')); await nextTick()
  await act(async () => release()); await wait(5); await nextTick()
  assert.equal(state().editing, true, 'still editing right after the id arrives')
  assert.equal(state().documentId, '42')
  await wait(60); await nextTick()
  assert.equal(state().editing, true, 'still editing once the linked editor has loaded')
  assert.doesNotMatch(pane().textContent, /未保存/)
  await unmount(); localStorage.clear()
})

test('linked permissions are scoped to the loaded document and the current graph role', async () => {
  control.role = 'editor'
  const { unmount, update, state, toggleMode } = await mountTool()
  try {
    await act(async () => update({ node: { id: 'n1', value: reference('42') } }))
    await wait(40)
    assert.equal(state().canEdit, true)
    await toggleMode()
    await act(async () => update({ readOnly: true }))
    assert.equal(state().canEdit, false)
    assert.equal(state().editing, false)
    assert.match(pane().textContent, /导图只读，正文不可编辑/)
    control.role = 'viewer'
    await act(async () => update({ readOnly: false, node: { id: 'n2', value: reference('99') } }))
    assert.equal(state().canEdit, false, 'the previous document cannot authorize a new selection')
    await wait(40)
    assert.match(pane().textContent, /正文未授权编辑/)
  } finally {
    await unmount()
  }
})

test('double-clicking a readable body enters edit mode; a viewer stays in reading mode', async () => {
  for (const [role, expected] of [['editor', true], ['viewer', false]]) {
    control.role = role
    const { unmount, update, state } = await mountTool()
    await act(async () => update({ node: { id: 'n1', title: 'N', value: reference('42') } }))
    await wait(60); await nextTick()
    assert.equal(state().editing, false, 'a linked body opens in reading mode')
    await act(async () => pane().querySelector('.node-details').dispatchEvent(new dom.window.MouseEvent('dblclick', { bubbles: true })))
    await nextTick()
    assert.equal(state().editing, expected)
    await unmount()
  }
})

test('a double-click inside the body editor iframe (events never reach the host) enters edit mode', async () => {
  for (const [role, expected] of [['editor', true], ['viewer', false]]) {
    control.role = role
    const { unmount, update, state } = await mountTool()
    await act(async () => update({ node: { id: 'n1', title: 'N', value: reference('42') } }))
    await wait(60); await nextTick()
    const frame = dom.window.document.createElement('iframe')
    pane().querySelector('.node-details').appendChild(frame)
    frame.dispatchEvent(new dom.window.Event('load'))
    const inner = frame.contentDocument
    inner.body.innerHTML = '<p>正文</p>'
    await act(async () => inner.querySelector('p').dispatchEvent(new frame.contentWindow.MouseEvent('dblclick', { bubbles: true })))
    await nextTick()
    assert.equal(state().editing, expected)
    await unmount()
  }
})

test('entering and leaving edit mode on a blank node without typing writes nothing', async () => {
  globalThis.localStorage = dom.window.localStorage; localStorage.clear(); control.role = 'editor'
  let created = 0
  const host = { graphId: 'g', create: async () => { created++; return '42' }, save: async () => {} }
  const { unmount, state, toggleMode, update } = await mountTool({ pendingHost: host })
  await toggleMode(); await wait(10)
  assert.equal(state().editing, true)
  await toggleMode(); await wait(10); await nextTick()
  assert.equal(state().editing, false)
  await act(async () => update({ node: { id: 'n2', title: 'M', value: [] } }))
  await act(async () => update({ node: { id: 'n1', title: 'N', value: [] } }))
  assert.equal(state().editing, false, 'reselecting starts in reading mode again')
  assert.equal(created, 0); assert.equal(localStorage.length, 0)
  assert.doesNotMatch(pane().textContent, /未保存/)
  await unmount()
})
