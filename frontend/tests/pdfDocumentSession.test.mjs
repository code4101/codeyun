import assert from 'node:assert/strict'
import test from 'node:test'
import { build } from 'esbuild'
import { fileURLToPath } from 'node:url'

const entry = fileURLToPath(new URL('../src/standard/library/resource-view/pdfDocumentSession.ts', import.meta.url))
const outlineEntry = fileURLToPath(new URL('../src/standard/library/resource-view/pdfOutlineSession.ts', import.meta.url))
const stubs = {
  runtime: `export const io = {};
    export const GlobalWorkerOptions = {};
    export function getDocument(options) { return io.open(options) }`,
  worker: `export default '/worker.mjs'`,
  api: `import { io } from 'pdfjs-dist';
    export const fetchPdfDocument = (...args) => io.detail(...args);
    export const fetchPdfReadingManifest = (...args) => io.manifest(...args);
    export const fetchPdfContentUrl = (...args) => io.url(...args);
    export const fetchPdfReadingSegments = (...args) => io.segments(...args);
    export const fetchPdfOutline = (...args) => io.readOutline(...args);
    export const savePdfOutline = (...args) => io.saveOutline(...args);`,
  cache: `import { io } from 'pdfjs-dist';
    export const readPdfBinary = key => io.readCache(key);
    export async function writePdfBinary(key, bytes) { io.writes.push([key, bytes]) }
    export async function deletePdfBinary(key) { io.evicted.push(key) }`,
}
const { outputFiles } = await build({
  stdin: { contents: `${[entry, outlineEntry].map(path => `export * from ${JSON.stringify(path.replaceAll('\\', '/'))}`).join('\n')}
    export { io } from 'pdfjs-dist'`,
    resolveDir: fileURLToPath(new URL('.', import.meta.url)) },
  bundle: true, write: false, format: 'esm', platform: 'node',
  plugins: [{ name: 'session-fixtures', setup(builder) {
    builder.onResolve({ filter: /^(pdfjs-dist|pdfjs-dist\/build\/pdf\.worker\.mjs\?url|@\/api\/pdfDocuments|\.\/pdfBinaryCache)$/ },
      ({ path }) => ({ path: { 'pdfjs-dist': 'runtime', 'pdfjs-dist/build/pdf.worker.mjs?url': 'worker',
        '@/api/pdfDocuments': 'api', './pdfBinaryCache': 'cache' }[path], namespace: 'fixture' }))
    builder.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({ contents: stubs[path] }))
  } }],
})
const { createPdfDocumentSession, createPdfOutlineSession, io } = await import(`data:text/javascript;base64,${Buffer.from(outputFiles[0].text).toString('base64')}`)
const deferred = () => Promise.withResolvers()
const detail = id => ({ id, content_hash: `revision-${id}`, size_bytes: 32, access: { capabilities: { can_read: true } } })

function setup(t) {
  const calls = []
  const cache = []
  Object.assign(io, {
    detail: async id => detail(id),
    manifest: async id => { calls.push(['manifest', id]); return { mode: 'original' } },
    url: async id => { calls.push(['url', id]); return { url: `/pdf/${id}`, expires_in: 900 } },
    readCache: async key => { cache.push(key); return null },
    writes: [], evicted: [],
  })
  const session = createPdfDocumentSession({ owner: () => 42, active: () => true, visible: () => true,
    onContentFailure: () => assert.fail('Unexpected terminal content failure') })
  t.after(() => session.dispose())
  return { session, calls, cache }
}

test('a late permission response cannot replace the current document or authorize its content', async t => {
  const { session, calls, cache } = setup(t)
  const pending = deferred()
  let oldSignal
  io.detail = (id, signal) => {
    if (id === 1) { oldSignal = signal; return pending.promise }
    return Promise.resolve({ ...detail(id), access: { capabilities: { can_read: false } } })
  }
  const old = session.load(1)
  await session.load(2)
  assert.equal(oldSignal.aborted, true)
  pending.resolve(detail(1))
  assert.equal(await old, null)
  await session.reloadContent()
  assert.equal(session.getSnapshot().detail, null)
  assert.match(session.getSnapshot().error, /不可访问/)
  assert.deepEqual(calls, [])
  assert.deepEqual(cache, [])
})

test('a switch destroys the old worker and starts fresh without waiting for its teardown', async t => {
  const { session, calls, cache } = setup(t)
  const opened = deferred()
  const worker = deferred()
  const teardown = deferred()
  let destroyCount = 0
  const currentDoc = { numPages: 5, getDownloadInfo: () => new Promise(() => {}) }
  const lateDoc = { numPages: 20, getDownloadInfo: async () => ({ length: 8 }), getData: async () => new Uint8Array(8) }
  io.open = ({ url }) => {
    if (url === '/pdf/1') {
      opened.resolve()
      return { promise: worker.promise, destroy() { destroyCount++; return teardown.promise } }
    }
    assert.equal(url, '/pdf/2')
    return { promise: Promise.resolve(currentDoc), destroy: async () => {} }
  }
  await session.load(1)
  const first = session.reloadContent()
  assert.equal(session.reloadContent(), first)
  await opened.promise
  await session.load(2)
  assert.equal(destroyCount, 1)
  await session.reloadContent()
  assert.equal(session.getSnapshot().document, currentDoc)
  worker.resolve(lateDoc)
  await first
  teardown.resolve()
  assert.equal(session.getSnapshot().document, currentDoc)
  assert.deepEqual(calls, [['manifest', 1], ['url', 1], ['manifest', 2], ['url', 2]])
  assert.deepEqual(cache, ['42:1:revision-1', '42:2:revision-2'])
  assert.deepEqual(io.writes, [])
})

test('range errors from two pages share one new signed connection', async t => {
  const { session, calls } = setup(t)
  let runtime = 0
  let destroyed = 0
  io.open = () => ({
    promise: Promise.resolve({ numPages: ++runtime, getDownloadInfo: async () => ({ length: 0 }) }),
    destroy: async () => { destroyed++ },
  })
  await session.load(1)
  await session.reloadContent()
  assert.equal(session.recover({ status: 403 }), true)
  assert.equal(session.recover({ status: 403 }), false)
  await session.reloadContent()
  assert.equal(session.getSnapshot().document.numPages, 2)
  assert.equal(destroyed, 1)
  assert.deepEqual(calls, [['manifest', 1], ['url', 1], ['manifest', 1], ['url', 1]])
})

const outline = (title, revision) => ({ entries: [{ id: 'chapter', page: 1, level: 0, title }], revision })

test('a conflicted outline retains its confirmed revision until it is reloaded', async t => {
  const session = createPdfOutlineSession()
  t.after(() => session.dispose())
  let latest = outline('Original', 'v1')
  const changes = outline('Edited', 'v3')
  const saves = []
  io.readOutline = async () => latest
  io.saveOutline = async (id, revision) => {
    saves.push([id, revision])
    if (revision === 'v1') throw { response: { data: { detail: '目录版本已变化' } } }
    return changes
  }
  await session.open(10, 'editor')
  await session.save(changes.entries)
  assert.equal(session.getSnapshot().error, '目录版本已变化')
  assert.equal(session.getSnapshot().canEdit, false)
  assert.deepEqual(session.getSnapshot().entries, latest.entries)
  await session.save(changes.entries)
  assert.deepEqual(saves, [[10, 'v1']])

  latest = outline('Concurrent edit', 'v2')
  await session.reload()
  assert.equal(session.getSnapshot().canEdit, true)
  await session.save(changes.entries)
  assert.deepEqual(saves, [[10, 'v1'], [10, 'v2']])
  assert.equal(session.getSnapshot().revision, 'v3')
})

test('switching outline scopes aborts stale reads and writes and preserves viewer access', async t => {
  const session = createPdfOutlineSession()
  t.after(() => session.dispose())
  const reading = deferred()
  const writing = deferred()
  let readSignal, writeSignal
  let writes = 0
  const confirmed = outline('Viewer copy', 'r2')
  io.readOutline = (id, signal) => {
    if (id === 1) { readSignal = signal; return reading.promise }
    return Promise.resolve(confirmed)
  }
  io.saveOutline = (id, revision, entries, signal) => {
    writes++
    writeSignal = signal
    return writing.promise
  }
  const staleRead = session.open(1, 'manager')
  await session.open(2, 'manager')
  assert.equal(readSignal.aborted, true)
  reading.resolve(outline('Stale read', 'r1'))
  await staleRead
  assert.deepEqual(session.getSnapshot().entries, confirmed.entries)

  const edit = outline('Stale write', 'r3')
  const staleWrite = session.save(edit.entries)
  await session.open(3, 'viewer')
  assert.equal(writeSignal.aborted, true)
  writing.resolve(edit)
  await staleWrite
  await session.save(edit.entries)
  assert.equal(writes, 1)
  assert.equal(session.getSnapshot().canEdit, false)
  assert.deepEqual(session.getSnapshot().entries, confirmed.entries)
})
