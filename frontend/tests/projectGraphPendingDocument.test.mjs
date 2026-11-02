import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const compiled = await build({ entryPoints: [path.join(frontend, 'src/plugins/modules/project-graph/pendingDocument.ts')], bundle: true, write: false, format: 'esm', platform: 'node' })
const { createPendingDocument, pendingDraftKey } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)

function memory() { const map = new Map(); return { map, getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, v), removeItem: k => map.delete(k) } }
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b }); return { promise, resolve, reject } }
const text = value => value.map(block => block.children.map(child => child.text).join('')).join('\n')
const block = s => [{ type: 'p', children: [{ text: s }] }]

test('input typed while the document id is being allocated is saved once it arrives', async () => {
  const storage = memory(), allocation = deferred(), saves = []
  const pending = createPendingDocument({ graphId: 'g', nodeId: 'n', clientKey: 'k', storage,
    create: () => allocation.promise, save: async (id, value) => { saves.push([id, text(value)]) } })
  pending.start()
  pending.input(block('he')); pending.input(block('hello'))
  assert.equal(pending.status, 'creating')
  assert.equal(JSON.parse(storage.getItem(pendingDraftKey('g', 'n', 'k'))).value[0].children[0].text, 'hello', 'draft is in localStorage before the id exists')
  allocation.resolve('42'); await pending.settled()
  assert.deepEqual(saves.at(-1), ['42', 'hello'])
  assert.equal(pending.status, 'saved'); assert.equal(storage.map.size, 0)
  pending.input(block('hello world')); await pending.settled()
  assert.deepEqual(saves.at(-1), ['42', 'hello world'])
})

test('typing during a save is not dropped', async () => {
  const gate = deferred(), saves = []
  let first = true
  const pending = createPendingDocument({ graphId: 'g', nodeId: 'n', create: async () => '7',
    save: async (_id, value) => { if (first) { first = false; await gate.promise } saves.push(text(value)) } })
  pending.input(block('a')); pending.start(); await new Promise(r => setTimeout(r, 0))
  pending.input(block('ab')); gate.resolve(); await pending.settled()
  assert.equal(saves.at(-1), 'ab')
})

test('a failed allocation keeps the draft visibly and a retry does not create a second document', async () => {
  const storage = memory(), documents = new Map()
  let calls = 0, lose = true
  // Server semantics: create is idempotent per node; the first response is lost in transit.
  const create = async () => { calls++; if (!documents.has('n')) documents.set('n', String(100 + documents.size)); if (lose) { lose = false; throw new Error('网络中断') } return documents.get('n') }
  const saved = []
  const states = []
  const pending = createPendingDocument({ graphId: 'g', nodeId: 'n', clientKey: 'k', storage, create,
    save: async (id, value) => { saved.push([id, text(value)]) }, onChange: state => states.push(state.status) })
  pending.input(block('keep me')); await pending.start()
  assert.equal(pending.status, 'failed'); assert.equal(pending.error, '网络中断')
  assert.ok(storage.getItem(pendingDraftKey('g', 'n', 'k')), 'draft survives the failure')
  pending.input(block('keep me too'))
  await pending.retry()
  assert.equal(calls, 2); assert.equal(documents.size, 1, 'retry reuses the node document')
  assert.deepEqual(saved, [['100', 'keep me too']])
  assert.equal(pending.status, 'saved'); assert.ok(states.includes('failed'))
})

test('nothing is created before the first input', async () => {
  let calls = 0
  const pending = createPendingDocument({ graphId: 'g', nodeId: 'n', create: async () => { calls++; return '1' }, save: async () => {} })
  await pending.settled()
  assert.equal(pending.status, 'idle'); assert.equal(calls, 0)
  pending.input(block('x')); await pending.settled()
  assert.equal(calls, 1); assert.equal(pending.status, 'saved')
})

test('a transient gateway failure retries by itself and recovers without a visible failure', async () => {
  const states = []
  let down = 2
  const gateway = () => Object.assign(new Error('图文件服务暂时不可用（502），请稍后重试'), { transient: true })
  const pending = createPendingDocument({ graphId: 'g', nodeId: 'n', create: async () => { if (down-- > 0) throw gateway(); return '9' },
    save: async () => {}, retryDelay: attempt => attempt < 5 ? 5 : undefined, onChange: state => states.push(state.status) })
  pending.input(block('x'))
  for (let i = 0; i < 50 && pending.status !== 'saved'; i++) await new Promise(r => setTimeout(r, 5))
  assert.equal(pending.status, 'saved'); assert.ok(states.includes('retrying')); assert.ok(!states.includes('failed'))
})

test('a persistent transient failure ends visibly failed; a non-transient one fails at once', async () => {
  const transient = createPendingDocument({ graphId: 'g', nodeId: 'n', create: async () => { throw Object.assign(new Error('502'), { transient: true }) },
    save: async () => {}, retryDelay: attempt => attempt < 2 ? 1 : undefined })
  transient.input(block('x'))
  for (let i = 0; i < 50 && transient.status !== 'failed'; i++) await new Promise(r => setTimeout(r, 5))
  assert.equal(transient.status, 'failed')
  const final = createPendingDocument({ graphId: 'g', nodeId: 'n', create: async () => { throw new Error('无权限') }, save: async () => {}, retryDelay: () => 1 })
  final.input(block('x')); await final.settled()
  assert.equal(final.status, 'failed')
})
