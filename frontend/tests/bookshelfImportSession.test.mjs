import assert from 'node:assert/strict'
import test from 'node:test'
import { build } from 'esbuild'
import { fileURLToPath } from 'node:url'

const frontend = fileURLToPath(new URL('../', import.meta.url))
const { outputFiles } = await build({
  absWorkingDir: frontend,
  stdin: { resolveDir: frontend, contents: `
      export { createBookshelfImportSession } from './src/standard/library/library/bookshelfImportSession'
      export { createBookshelfLayoutSession } from './src/standard/library/library/bookshelfLayoutSession'
      export { uploadPdfDocument } from './src/api/pdfDocuments'
      export { default as api } from '@/api'
  ` },
  bundle: true, write: false, format: 'esm', platform: 'node',
  plugins: [{ name: 'import-http-fixture', setup(builder) {
    builder.onResolve({ filter: /^@\/api\// }, ({ path }) => ({
      path: fileURLToPath(new URL(`../src/${path.slice(2)}.ts`, import.meta.url)),
    }))
    builder.onResolve({ filter: /^(axios|@\/api|\.\/index)$/ }, ({ path }) =>
      ({ namespace: 'fixture', path: path === 'axios' ? 'axios' : 'http' }))
    builder.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({
      contents: path === 'axios' ? 'export default { isAxiosError: () => false }' : 'export default {}',
    }))
  } }],
})
const { api, createBookshelfImportSession, createBookshelfLayoutSession, uploadPdfDocument } =
  await import(`data:text/javascript;base64,${Buffer.from(outputFiles[0].text).toString('base64')}`)

const uploadPath = '/pdf-documents/upload-sessions'
const pdf = () => new File(['fixture'], 'pending.pdf', { type: 'application/pdf' })
const catalog = {
  getSnapshot: () => ({ selected: 'source', shelves: [{ id: 'source', is_owned: true }] }),
  subscribe: () => () => {},
  reloadShelves: () => assert.fail('A stale upload must not refresh the active account'),
}

test('changing the account generation stops chunks, completion and the remaining files', async () => {
  const started = Promise.withResolvers()
  const response = Promise.withResolvers()
  const calls = []
  let generation = 0
  api.post = async path => {
    calls.push(['post', path])
    return { data: { upload_id: 'pending', received_bytes: 0, chunk_size: 4 } }
  }
  api.put = async (path, chunk, config) => {
    calls.push(['put', path])
    assert.equal(chunk.size, 4)
    assert.equal(config.params.offset, 0)
    started.resolve()
    return response.promise
  }
  api.delete = async path => { calls.push(['delete', path]) }
  const session = createBookshelfImportSession(catalog, {
    owner: () => 42, generation: () => generation, active: () => true, settleLayout: async () => {},
  })
  try {
    const running = session.run([pdf(), new File(['chapter'], 'remaining.epub')], null)
    await started.promise
    assert.equal(session.getSnapshot().shelf, 'source')
    generation++
    response.resolve({ data: { received_bytes: 4 } })
    await running
    assert.deepEqual(calls, [['post', uploadPath], ['put', `${uploadPath}/pending/chunk`]])
    assert.deepEqual(session.getSnapshot(), { shelf: null, notice: null })
  } finally {
    session.dispose()
  }
})

test('a stalled PDF chunk fails and cleans up its session under the same account', async () => {
  const calls = []
  api.post = async path => {
    calls.push(['post', path])
    return { data: { upload_id: 'stalled', received_bytes: 0, chunk_size: 4 } }
  }
  api.put = async path => {
    calls.push(['put', path])
    return { data: { received_bytes: 0 } }
  }
  api.delete = async path => { calls.push(['delete', path]) }
  await assert.rejects(uploadPdfDocument(pdf()), /Invalid PDF upload offset/)
  assert.deepEqual(calls, [['post', uploadPath], ['put', `${uploadPath}/stalled/chunk`], ['delete', `${uploadPath}/stalled`]])
})

function fakeLayout() {
  const document = (id, shelf, position, folder_id = null) => ({
    id, bookshelf_placement: { pdf_id: id, shelf_index: shelf, position_index: position, orientation: 'spine_vertical', folder_id },
  })
  const resources = {
    documents: [document(1, 0, 0), document(2, 0, 2), document(3, 1, 0), document(4, 0, 3, 'f')],
    ebooks: [], skill: null, skillProgress: null, folders: [{ id: 'f', shelf_index: 0, position_index: 1 }],
  }
  const state = { selected: 'source', shelves: [{ id: 'source', is_owned: true }], resources, failures: {} }
  const refreshed = []
  return {
    refreshed, getSnapshot: () => state,
    commitResources(changes) { state.resources = { ...state.resources, ...changes } },
    async refresh(kind) { refreshed.push(kind); state.resources = resources },
  }
}

test('a later layout edit uses the recovered row after a failed save and preserves hidden books and folders', async t => {
  const catalog = fakeLayout()
  const started = Promise.withResolvers()
  const failed = Promise.withResolvers()
  const calls = []
  api.put = async (path, payload) => {
    calls.push([path, payload])
    if (calls.length === 1) { started.resolve(); return failed.promise }
    return { data: payload.items }
  }
  const layout = createBookshelfLayoutSession(catalog, { owner: () => 42, generation: () => 0 })
  t.after(() => layout.dispose())
  layout.moveToRow('pdf:1', { shelfIndex: 1, before: 'pdf:3' })
  await started.promise
  assert.equal(catalog.getSnapshot().resources.documents[0].bookshelf_placement.shelf_index, 1)
  layout.moveToRow('pdf:3', { shelfIndex: 0, before: 'folder:f' })
  assert.equal(calls.length, 1)
  failed.reject(new Error('fixture failed write'))
  await layout.settle()
  assert.equal(catalog.refreshed.length, 4)
  assert.equal(calls[1][0], '/pdf-documents/library-layout')
  assert.deepEqual(calls[1][1].items.map(item => item.resource_id), ['1', '3', 'f', '2'])
  assert.equal(catalog.getSnapshot().resources.documents.find(item => item.id === 4).bookshelf_placement.folder_id, 'f')
})

test('rotating only writes the target PDF and a queued rollover cannot write under a new account generation', async t => {
  const catalog = fakeLayout()
  const started = Promise.withResolvers()
  const response = Promise.withResolvers()
  const calls = []
  let generation = 0
  api.put = async (path, payload) => {
    calls.push([path, payload])
    started.resolve()
    return response.promise
  }
  const layout = createBookshelfLayoutSession(catalog, { owner: () => 42, generation: () => generation })
  t.after(() => layout.dispose())
  layout.rotate({ kind: 'pdf', id: 4 })
  await started.promise
  layout.rotate({ kind: 'pdf', id: 2 })
  generation++
  response.resolve({ data: calls[0][1].placements })
  await layout.settle()
  assert.deepEqual(calls, [['/pdf-documents/bookshelf-layout', { placements: [
    { pdf_id: 4, shelf_index: 0, position_index: 3, folder_id: 'f', orientation: 'spine_horizontal' },
  ] }]])
})
