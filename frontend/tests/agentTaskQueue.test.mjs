import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { parse, compileScript } from '@vue/compiler-sfc'
import { JSDOM } from 'jsdom'

const dom = new JSDOM('<body><div id="app"></div></body>', { url: 'http://localhost/', pretendToBeVisual: true })
for (const key of ['window', 'document', 'Document', 'Element', 'HTMLElement', 'SVGElement', 'Node', 'MutationObserver', 'MessageEvent', 'getComputedStyle', 'location', 'localStorage'])
  globalThis[key] = dom.window[key]
const { createApp, h, nextTick, ref } = await import('vue')
const { createElement, createRef } = await import('react')
const { createRoot } = await import('react-dom/client')
const { flushSync } = await import('react-dom')
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
// Controllable public API surface (src/api/agentTasks.ts).
const apiMock = `export const calls={list:0,actions:[],saved:[],submitted:[]}; export const control={tasks:[],canExecute:true,settings:{backend:'cc',ollamaModel:'',maxParallel:2},models:null,hold:null};
export async function listAgentTasks(documentId){calls.list++;calls.lastDocument=documentId;if(control.listFail)throw new Error('backend restarting');const result={tasks:documentId==null?control.tasks:control.tasks.filter(t=>String(t.documentId)===String(documentId)),settings:control.settings,canExecute:control.canExecute};const hold=control.listHold;if(hold)await hold;return result}
export async function agentTaskAction(id,action,expectedVersion){calls.actions.push({id,action,expectedVersion});if(control.hold)await control.hold;return {...control.tasks.find(t=>t.id===id),state:action==='cancel'?'cancelled':'ready',version:9}}
export async function listPlannerModels(){if(!control.models)throw new Error('offline');return control.models}
export async function savePlannerSettings(value){calls.saved.push(value);control.settings={...value};return value}
export async function submitConversationDraft(body){calls.submitted.push(body);return {task:{id:'t',state:'ready'},document:{}}}`
const compiled = await build({
  stdin: { contents: `export {AgentTaskQueue as Queue} from './src/features/agent-tasks/AgentTaskQueue.tsx'; export {default as PlateEditor} from './tests/fixtures/VuePlateEditorHarness.ts'; export {calls,control} from '@/api/agentTasks'; export {useDocumentAgentTasks} from './src/features/agent-tasks/documentAgentTasks.ts'; export {subscribeDocumentAgentStatus} from './src/components/rich-text/documentAgentStatus.ts';`, resolveDir: frontend },
  bundle: true, write: false, format: 'esm', platform: 'node', loader: { '.css': 'empty' },
  plugins: [{ name: 'agent-queue-test', setup(builder) {
    builder.onResolve({ filter: /^vue$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/vue/index.mjs')).href, external: true }))
    builder.onResolve({ filter: /^react$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/react/index.js')).href, external: true }))
    builder.onResolve({ filter: /^react-dom\/client$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/react-dom/client.js')).href, external: true }))
    builder.onResolve({ filter: /^axios$/ }, () => ({ path: pathToFileURL(path.join(frontend, 'node_modules/axios/index.js')).href, external: true }))
    builder.onResolve({ filter: /^element-plus$/ }, () => ({ namespace: 'message-mock', path: 'message' }))
    builder.onLoad({ filter: /.*/, namespace: 'message-mock' }, () => ({ contents: 'export const ElMessage={error(){},info(){}}' }))
    builder.onResolve({ filter: /^@\/api\/agentTasks$/ }, () => ({ namespace: 'mock', path: 'api' }))
    builder.onResolve({ filter: /^@\/api$/ }, () => ({ namespace: 'http-mock', path: 'http' }))
    builder.onLoad({ filter: /.*/, namespace: 'http-mock' }, () => ({ contents: 'export default { post(){throw new Error("Unexpected HTTP write in queue test")} }', loader: 'js' }))
    builder.onResolve({ filter: /^@\// }, args => ({ path: path.join(frontend, 'src', args.path.slice(2)) + (path.extname(args.path) ? '' : '.ts') }))
    builder.onLoad({ filter: /.*/, namespace: 'mock' }, () => ({ contents: apiMock, resolveDir: frontend, loader: 'ts' }))
    builder.onLoad({ filter: /\.vue$/ }, async ({ path: filename }) => {
      const { descriptor, errors } = parse(await readFile(filename, 'utf8'), { filename })
      assert.deepEqual(errors, [])
      return { contents: compileScript(descriptor, { id: filename, inlineTemplate: true }).content, loader: 'ts' }
    })
  } }],
})
const { Queue, PlateEditor, calls, control, useDocumentAgentTasks, subscribeDocumentAgentStatus } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
const settle = async () => { for (let i = 0; i < 3; i++) { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)) } }
const root = () => document.getElementById('app')
const buttons = () => [...root().querySelectorAll('button')]
const button = text => buttons().find(item => item.textContent.trim() === text)
function mountQueue(props = {}, ref) {
  const app = createRoot(root())
  flushSync(() => app.render(createElement(Queue, { ...props, ref })))
  return app
}

test('queue shows Chinese state, wait and dependency; actions send expected version and disable while pending', async () => {
  control.tasks = [
    { id: 'a', title: '整理接口', state: 'running', executor: 'codex', attemptCount: 1, version: 3, documentId: '42', updatedAt: 1 },
    { id: 'b', title: '补测试', state: 'waiting', waitReason: 'dependency', dependsOn: ['a'], executor: 'cc', version: 1, documentId: '7', updatedAt: 2 },
  ]
  const app = mountQueue({ documentId: '42' }); await settle()
  assert.equal(calls.lastDocument, '42')
  let text = root().textContent
  assert.match(text, /整理接口/); assert.match(text, /执行中/); assert.match(text, /Codex/)
  assert.doesNotMatch(text, /补测试/, 'current-document filter is the default inside a document')
  root().querySelector('input[value="all"]').click(); await settle()
  assert.equal(calls.lastDocument, null, '全部 reloads the owner-global queue')
  text = root().textContent
  assert.match(text, /等待前置任务完成/); assert.match(text, /依赖：整理接口（执行中）/)
  let release; control.hold = new Promise(resolve => { release = resolve })
  const cancel = buttons().filter(item => item.textContent.trim() === '取消')[0]
  cancel.click(); await settle()
  assert.equal(cancel.disabled, true)
  cancel.click(); await settle()
  assert.deepEqual(calls.actions, [{ id: 'a', action: 'cancel', expectedVersion: 3 }], 'double click sends one request')
  release(); control.hold = null; await settle()
  app.unmount()
})

test('read-only accounts see the queue without actions', async () => {
  control.canExecute = false
  control.tasks = [{ id: 'c', title: '失败任务', state: 'failed', error: 'timeout', version: 1 }]
  const app = mountQueue(); await settle()
  assert.match(root().textContent, /本次执行超时/)
  assert.equal(button('重试'), undefined)
  app.unmount(); control.canExecute = true
})

test('switching accounts drops a late task response and its write controls', async () => {
  const subscribers = new Set()
  let generation = 0
  const account = {
    getGeneration: () => generation,
    subscribe: listener => { subscribers.add(listener); return () => subscribers.delete(listener) },
  }
  let release
  control.listHold = new Promise(resolve => { release = resolve })
  control.tasks = [{ id: 'old', title: '旧账号任务', state: 'running', documentId: '42', version: 4 }]
  control.canExecute = true
  const app = mountQueue({ documentId: '42', account })
  try {
    await settle()
    control.listHold = null
    control.tasks = [{ id: 'new', title: '新账号任务', state: 'running', documentId: '42', version: 1 }]
    control.canExecute = false
    generation += 1
    for (const listener of subscribers) listener()
    await settle()
    release()
    await settle()
    assert.match(root().textContent, /新账号任务/)
    assert.doesNotMatch(root().textContent, /旧账号任务/)
    assert.equal(button('取消'), undefined)
  } finally {
    release()
    app.unmount()
    control.listHold = null
    control.canExecute = true
  }
})

test('planner settings default to CC; Ollama models come from the endpoint without silent fallback', async () => {
  control.tasks = []
  control.settings = { backend: 'ollama', ollamaModel: 'qwen3:8b', maxParallel: 2 }
  control.models = null
  const app = mountQueue(); await settle()
  button('规划设置').click(); await settle()
  const select = root().querySelector('select[aria-label="Ollama 模型"]')
  assert.equal(select.value, 'qwen3:8b', 'saved model stays selected while the endpoint is unavailable')
  assert.match(root().textContent, /不会改用其他模型/)
  control.models = { models: ['llama3'], defaultModel: 'llama3' }
  button('刷新模型').click(); await settle()
  assert.equal(select.value, 'qwen3:8b')
  assert.match(root().textContent, /端点未列出/)
  root().querySelector('input[value="cc"]').click(); await settle()
  root().querySelector('form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true })); await settle()
  assert.deepEqual(calls.saved.at(-1), { backend: 'cc', ollamaModel: 'qwen3:8b', maxParallel: 2 })
  app.unmount()
  control.settings = { backend: 'cc', ollamaModel: '', maxParallel: 2 }
})

test('queue polling pauses while the page is hidden', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  let state = 'visible'
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
  const app = mountQueue()
  for (let i = 0; i < 5; i++) await nextTick()
  await Promise.resolve(); await Promise.resolve()
  const first = calls.list
  t.mock.timers.tick(4000); await Promise.resolve(); await Promise.resolve(); await nextTick()
  assert.ok(calls.list > first, 'polls while visible')
  state = 'hidden'; document.dispatchEvent(new dom.window.Event('visibilitychange'))
  const hidden = calls.list
  t.mock.timers.tick(20000); await Promise.resolve(); await nextTick()
  assert.equal(calls.list, hidden)
  app.unmount()
  delete document.visibilityState
})

test('editor bridge: correlated submit calls the host once and reports errors without touching the draft', async () => {
  const submissions = []
  const readOnly = ref(false)
  let fail = false, capability = true, notice = ''
  const app = createApp({ setup: () => () => h(PlateEditor, { modelValue: JSON.stringify({ schema: 'codeyun.plate', version: 1, value: [{ type: 'p', children: [{ text: '' }] }] }), readOnly: readOnly.value, contentKey: 'doc:42',
    submitDraft: async value => { submissions.push(value); if (fail) throw new Error('正文尚未保存'); return notice ? { notice } : undefined },
    agentCapability: async () => capability }) })
  app.mount('#app'); await settle()
  const frame = root().querySelector('iframe')
  const session = new URL(frame.src, location.href).searchParams.get('session')
  const outgoing = []
  frame.contentWindow.postMessage = message => outgoing.push(message)
  frame.contentWindow.codeyunPlateSnapshot = () => null
  const fromFrame = (type, payload, id) => window.dispatchEvent(new dom.window.MessageEvent('message', {
    data: { channel: 'codeyun.plate', version: 1, session, type, id, payload }, source: frame.contentWindow, origin: location.origin }))
  fromFrame('ready'); await settle()
  const load = outgoing.find(message => message.type === 'load')
  fromFrame('agent-capability-request'); await settle()
  assert.deepEqual(outgoing.filter(message => message.type === 'agent-capability').at(-1).payload, { canSubmit: true })
  const blocks = [{ type: 'p', children: [{ text: '1、问题' }] }, { type: 'img', url: 'data:x', children: [{ text: '' }] }]
  fromFrame('submit-draft', { conversationId: 'c', draftId: 'd', executor: 'codex', blocks, contentKey: 'doc:42', loadId: load.payload.loadId }, 'r1'); await settle()
  assert.deepEqual(submissions, [{ conversationId: 'c', draftId: 'd', executor: 'codex', blocks }])
  assert.deepEqual(outgoing.filter(message => message.type === 'submit-result').at(-1), { channel: 'codeyun.plate', version: 1, session, type: 'submit-result', id: 'r1', payload: { ok: true } })
  notice = '文档暂时无法读取'
  fromFrame('submit-draft', { conversationId: 'c', draftId: 'd', executor: 'codex', blocks, contentKey: 'doc:42', loadId: load.payload.loadId }, 'n1'); await settle()
  assert.deepEqual(outgoing.find(message => message.id === 'n1').payload, { ok: true, notice: '文档暂时无法读取' }, 'null-document replay is reported, not an error')
  notice = ''
  capability = null
  fromFrame('agent-capability-request'); await settle()
  assert.deepEqual(outgoing.filter(message => message.type === 'agent-capability').at(-1).payload, { canSubmit: null }, 'unknown is forwarded for retry')
  fail = true
  fromFrame('submit-draft', { conversationId: 'c', draftId: 'd', executor: 'cc', blocks, contentKey: 'doc:42', loadId: load.payload.loadId }, 'r2'); await settle()
  assert.deepEqual(outgoing.find(message => message.id === 'r2').payload, { error: '正文尚未保存' })
  fromFrame('submit-draft', { conversationId: 'c', draftId: 'd', executor: 'cc', blocks, contentKey: 'other', loadId: load.payload.loadId }, 'r3'); await settle()
  assert.match(outgoing.find(message => message.id === 'r3').payload.error, /正文已切换/)
  readOnly.value = true; await settle()
  assert.deepEqual(outgoing.filter(message => message.type === 'agent-capability').at(-1).payload, { canSubmit: false }, 'read-only revokes capability')
  fromFrame('submit-draft', { conversationId: 'c', draftId: 'd', executor: 'cc', blocks, contentKey: 'doc:42', loadId: load.payload.loadId + 1 }, 'r4'); await settle()
  assert.match(outgoing.find(message => message.id === 'r4').payload.error, /不可提交/)
  assert.equal(submissions.length, 3)
  app.unmount()
})

test('document capability: a failed check is unknown (retried), never a cached denial; logins are fenced', async () => {
  control.tasks = []; control.canExecute = true; control.listFail = true
  localStorage.setItem('token', 'admin')
  const sub = useDocumentAgentTasks('55')
  assert.equal(await sub.capability(), null, 'network failure is unknown')
  control.listFail = false
  assert.equal(await sub.capability(), true, 'next request re-checks instead of serving a cached false')
  control.canExecute = false
  assert.equal(await sub.capability(), true, 'a real server answer is cached')
  localStorage.setItem('token', 'viewer')
  assert.equal(await sub.capability(), false, 'another login never reuses the previous answer')
  sub.release(); localStorage.removeItem('token'); control.canExecute = true
})

test('a released subscriber in flight cannot publish into a newer subscriber for the same document', async () => {
  const seen = []
  const stop = subscribeDocumentAgentStatus(value => seen.push(value))
  let release; control.listHold = new Promise(resolve => { release = resolve })
  control.tasks = [{ id: 'old', documentId: '77', conversationId: 'c', roundId: 'r', state: 'running' }]
  const first = useDocumentAgentTasks('77')
  const pending = first.capability()
  first.release()
  const second = useDocumentAgentTasks('77')
  control.listHold = null
  release(); await pending
  assert.equal(seen.at(-1).some(task => task.roundId === 'r'), false)
  second.release(); stop(); control.tasks = []
})

test('a queue GET that started before a settings save cannot restore the old planner settings', async () => {
  control.tasks = []; control.listHold = null
  control.settings = { backend: 'cc', ollamaModel: '', maxParallel: 2 }
  const queue = createRef()
  const app = mountQueue({}, queue); await settle()
  button('规划设置').click(); await settle()
  root().querySelector('input[value="codex"]').click(); await settle()
  const parallel = root().querySelector('.parallel input')
  assert.equal(parallel.max, '8')
  Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, 'value').set.call(parallel, '12')
  parallel.dispatchEvent(new dom.window.Event('input', { bubbles: true })); await settle()
  // A slow GET reads the old backend ('cc') and is still pending when the save succeeds.
  let release; control.listHold = new Promise(resolve => { release = resolve })
  const stale = queue.current.reload(); await settle()
  control.listHold = null
  root().querySelector('form').dispatchEvent(new dom.window.Event('submit', { bubbles: true, cancelable: true })); await settle()
  assert.deepEqual(calls.saved.at(-1), { backend: 'codex', ollamaModel: '', maxParallel: 8 }, 'client clamps to the backend range 1..8')
  release(); await stale; await settle()
  assert.equal(root().querySelector('input[value="codex"]').checked, true, 'stale GET does not reset the saved form')
  assert.match(root().textContent, /规划：Codex · 并行 8/)
  app.unmount()
})
