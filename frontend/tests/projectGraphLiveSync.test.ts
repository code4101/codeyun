import assert from 'node:assert/strict'
import test from 'node:test'
import { createDocumentSync } from '../src/plugins/modules/project-graph/documentSync.ts'
import { createRemoteSync, mergeRemote } from '../../integrations/project-graph/overlay/remoteSync.ts'
import { stageToObjects } from '../../integrations/project-graph/overlay/graphObjects.ts'

type Objects = Record<string, any>
const encode = (objects: Objects) => new TextEncoder().encode(JSON.stringify(objects))
const decode = async (bytes: Uint8Array): Promise<Objects> => JSON.parse(new TextDecoder().decode(bytes))
const node = (uuid: string, text = uuid) => ({ _: 'TextNode', uuid, text, createdAt: 1000, updatedAt: 1000 })
const initial = stageToObjects([node('root'), { _: 'LineEdge', uuid: 'edge', source: node('leaf'), target: { $: '/0' } }])

/** Server with revision checks; counts content reads separately from heads. */
function server(start = initial) {
  const s = { revision: 1, bytes: encode(start), role: 'editor' as 'editor' | 'viewer', collaborative: false, reads: 0, heads: 0, writes: 0, denied: false }
  const storage = {
    async head() { if (s.denied) throw new Error('文件不存在'); s.heads++; return { revision: s.revision, role: s.role, collaborative: s.collaborative, updatedAt: 0 } },
    async read() { s.reads++; return { id: '1', title: 't', revision: s.revision, bytes: s.bytes, role: s.role, collaborative: s.collaborative, updatedAt: 0 } },
    async write(_id: string, _t: string, bytes: Uint8Array, expected: number) {
      if (expected !== s.revision) throw new Error('409 版本冲突')
      s.writes++; s.revision++; s.bytes = bytes
      return { id: '1', title: 't', revision: s.revision, bytes, updatedAt: 0 }
    },
  }
  return { s, storage }
}

/** One browser tab: host DocumentSync + frame RemoteSync over a live canvas. */
async function client(srv: ReturnType<typeof server>) {
  const host = createDocumentSync(srv.storage as any, '1', () => 't')
  host.open(await srv.storage.read() as any); srv.s.reads--
  let canvas: Objects = await decode(srv.s.bytes)
  let lastSaved = JSON.stringify(canvas)
  const c = {
    get canvas() { return canvas }, set canvas(value) { canvas = value },
    reports: [] as string[], reopens: [] as string[], beforeCapture: undefined as undefined | (() => void),
    host, sync: undefined as any, dirty: () => JSON.stringify(canvas) !== lastSaved,
    edit(change: (o: Objects) => void) { canvas = structuredClone(canvas); change(canvas) },
    async save() {
      await c.sync.running
      const before = JSON.stringify(canvas)
      await host.write(encode(canvas)); lastSaved = before
    },
  }
  c.sync = createRemoteSync({
    request: async (type, payload: any) => type === 'remote-pull' ? host.pull(payload.known) : host.accept(payload.revision),
    read: decode,
    local: async () => { const hook = c.beforeCapture; c.beforeCapture = undefined; hook?.(); await null; return structuredClone(canvas) },
    version: () => JSON.stringify(canvas),
    dirty: () => !host.readOnly && c.dirty(),
    apply: (_current, next, clean) => { canvas = structuredClone(next); if (clean) lastSaved = JSON.stringify(canvas) },
    report: m => c.reports.push(m),
    reopen: m => c.reopens.push(m),
  })
  return c
}
const addNode = (o: Objects, id: string) => { o[id] = node(id); o['@order'].value.push(id) }

test('A adds a node; idle B pulls it without saving or reloading, then probes stay cheap', async () => {
  const srv = server(), a = await client(srv), b = await client(srv)
  a.edit(o => addNode(o, 'fromA')); await a.save()
  await b.sync.pull()
  assert.ok(b.canvas.fromA); assert.deepEqual(b.canvas['@order'].value.slice(-1), ['fromA'])
  assert.equal(b.dirty(), false); assert.equal(srv.s.writes, 1); assert.equal(b.host.revision, 2)
  const reads = srv.s.reads
  await b.sync.pull(); await a.sync.pull()
  assert.equal(srv.s.reads, reads, 'unchanged head (and own save) never downloads content')
  assert.equal(srv.s.heads >= 3, true)
})

test('B dirty draft and A remote addition both survive, including both @order appends', async () => {
  const srv = server(), a = await client(srv), b = await client(srv)
  b.edit(o => addNode(o, 'fromB'))
  a.edit(o => addNode(o, 'fromA')); await a.save()
  await b.sync.pull()
  assert.ok(b.canvas.fromA && b.canvas.fromB)
  assert.deepEqual(b.canvas['@order'].value.slice(-2), ['fromA', 'fromB'])
  assert.equal(b.dirty(), true)
  await b.save() // uses the accepted revision/base: no 409
  const saved = await decode(srv.s.bytes)
  assert.ok(saved.fromA && saved.fromB); assert.equal(srv.s.revision, 3)
})

test('typing during the remote read/capture is retried, never dropped; save waits for the pull', async () => {
  const srv = server(), a = await client(srv), b = await client(srv)
  a.edit(o => addNode(o, 'fromA')); await a.save()
  b.beforeCapture = () => b.edit(o => { o.root = { ...o.root, text: 'typing' } })
  const pulling = b.sync.pull(), saving = b.save()
  await Promise.all([pulling, saving])
  const saved = await decode(srv.s.bytes)
  assert.equal(saved.root.text, 'typing'); assert.ok(saved.fromA)
  assert.equal(srv.s.revision, 3)
})

test('same-field conflict keeps the live draft, reports once and does not refetch', async () => {
  const srv = server(), a = await client(srv), b = await client(srv)
  b.edit(o => { o.root = { ...o.root, text: 'B' } })
  a.edit(o => { o.root = { ...o.root, text: 'A' } }); await a.save()
  await b.sync.pull(); const reads = srv.s.reads
  await b.sync.pull()
  assert.equal(b.canvas.root.text, 'B'); assert.equal(b.reports.length, 1)
  assert.equal(srv.s.reads, reads); assert.equal(b.host.revision, 1, 'host base stays at the last accepted revision')
})

test('viewer sees remote changes and never writes', async () => {
  const srv = server(); srv.s.role = 'viewer'
  const v = await client(srv); srv.s.role = 'editor'
  // Role in head must stay viewer for this viewer: model per-client roles via a dedicated server view.
  const head = srv.storage.head; (srv.storage as any).head = async () => ({ ...(await head()), role: 'viewer' })
  const writes = srv.s.writes
  srv.s.bytes = encode({ ...initial, x: node('x'), '@order': { value: [...initial['@order'].value, 'x'] } }); srv.s.revision++
  await v.sync.pull()
  assert.ok(v.canvas.x); assert.equal(v.dirty(), false); assert.equal(srv.s.writes, writes)
})

test('ACL revocation reports once; collaborative switch stops sync for reopen', async () => {
  const srv = server(), b = await client(srv)
  srv.s.denied = true
  await b.sync.pull(); await b.sync.pull()
  assert.deepEqual(b.reports, ['文件不存在'])
  srv.s.denied = false; srv.s.collaborative = true
  await b.sync.pull(); const heads = srv.s.heads
  await b.sync.pull()
  assert.equal(b.reopens.length, 1); assert.equal(srv.s.heads, heads, 'stopped after mode change')
})

test('close during a pull and stale accepts have no effect', async () => {
  const srv = server(), a = await client(srv), b = await client(srv)
  a.edit(o => addNode(o, 'fromA')); await a.save()
  const before = structuredClone(b.canvas)
  const pulling = b.sync.pull(); b.sync.stop(); b.host.close()
  await pulling
  assert.deepEqual(b.canvas, before); assert.equal(b.host.revision, 1)
  // Accepting a revision that was never offered (or out of order) is ignored.
  const c = await client(srv)
  assert.equal(await c.host.accept(99), 2)
})

test('remote deletion of a node the draft still references is a kept conflict', () => {
  const base = initial, remote = structuredClone(initial)
  delete remote.leaf; remote['@order'].value = remote['@order'].value.filter((id: string) => id !== 'leaf' && id !== 'edge'); delete remote.edge
  const local = structuredClone(initial); local.edge = { ...local.edge, text: 'kept' }
  assert.throws(() => mergeRemote(base, local, remote), /其他设备/)
})

test('save ack: a node added after the PUT was sent and a server-merged remote node both survive', () => {
  const submitted = structuredClone(initial); addNode(submitted, 'X1')
  const local = structuredClone(submitted); addNode(local, 'LOCAL-LATE-NODE')
  const saved = structuredClone(submitted); addNode(saved, 'REMOTE-DURING-SAVE')
  const next = mergeRemote(submitted, local, saved)
  assert.ok(next['LOCAL-LATE-NODE'] && next['REMOTE-DURING-SAVE'] && next.X1)
  assert.deepEqual(next['@order'].value.slice(-3), ['X1', 'REMOTE-DURING-SAVE', 'LOCAL-LATE-NODE'])
})

function probe(response: any, local: () => Promise<Objects>, busy = () => false) {
  const calls = { apply: 0, accept: 0, extras: 0 }
  const sync = createRemoteSync({
    request: async type => { if (type === 'remote-accept') { calls.accept++; return 2 } return response },
    read: decode, local, version: () => 'v', dirty: () => false, busy,
    apply: () => { calls.apply++ }, afterApply: async () => { calls.extras++ },
    report: () => {}, reopen: () => {},
  })
  return { sync, calls }
}

test('stop while the local capture is pending: no apply, no extras, no accept', async () => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  const { sync, calls } = probe({ revision: 2, bytes: encode(initial), baseBytes: encode(initial) }, async () => { await gate; return initial })
  const pulling = sync.pull()
  await new Promise(resolve => setImmediate(resolve))
  sync.stop(); release(); await pulling
  assert.deepEqual(calls, { apply: 0, accept: 0, extras: 0 })
})

test('an active native text editor defers the remote apply until it closes, re-checked after capture', async () => {
  let editing = false
  const { sync, calls } = probe({ revision: 2, bytes: encode(initial), baseBytes: encode(initial) },
    async () => { editing = true; return initial }, () => editing)
  await sync.pull()
  assert.deepEqual(calls, { apply: 0, accept: 0, extras: 0 }, 'editor opened during capture')
  editing = false
  const later = probe({ revision: 2, bytes: encode(initial), baseBytes: encode(initial) }, async () => initial, () => editing)
  await later.sync.pull()
  assert.deepEqual(later.calls, { apply: 1, accept: 1, extras: 1 })
})

test('host never offers a read older than its accepted revision, and close blocks accepts', async () => {
  const srv = server(), b = await client(srv)
  srv.s.revision = 5 // head advanced, but the content read is stale (e.g. replica/lag)
  const read = srv.storage.read; (srv.storage as any).read = async () => ({ ...(await read()), revision: 1 })
  assert.deepEqual(await b.host.pull(0), { revision: 1 })
  ;(srv.storage as any).read = read
  assert.equal((await b.host.pull(0) as any).revision, 5)
  b.host.close()
  assert.equal(await b.host.accept(5), 1)
})
