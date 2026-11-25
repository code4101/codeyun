import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

const root = fileURLToPath(new URL('../', import.meta.url))
const compiled = await build({
  stdin: {
    contents: "export * from './src/api/noteRepository'; export { createNoteWorkspaceState } from './src/features/notes/noteWorkspaceTabs'; export { calls } from '@/api'",
    resolveDir: root,
  },
  alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) },
  bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external', metafile: true,
  plugins: [{
    name: 'note-requests',
    setup(builder) {
      builder.onResolve({ filter: /^@\/api$/ }, () => ({ path: 'api', namespace: 'fixture' }))
      builder.onLoad({ filter: /^api$/, namespace: 'fixture' }, () => ({
        contents: `
          export const calls = [];
          function send(path, body, { signal } = {}) {
            return new Promise(resolve => calls.push({ path, body, signal, resolve }));
          }
          const read = (path, options) => send(path, undefined, options);
          export default { post: send, put: send, get: read, delete: read };
        `,
      }))
    },
  }],
})
const module = { exports: {} }
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(
  createRequire(new URL('../package.json', import.meta.url)), module, module.exports,
)
const { createNoteRepository, createNoteWorkspaceState, calls } = module.exports

test('repository runs without loading a frontend framework', () => {
  const imports = Object.values(compiled.metafile.outputs).flatMap(output => output.imports)
  assert.ok(imports.every(({ path }) => !/^(?:@vue\/|vue(?:$|\/)|pinia(?:$|\/)|element-plus(?:$|\/))/.test(path)))
})

test('closed and disposed views cancel reads and ignore late responses', async () => {
  const repo = createNoteRepository()
  const workspace = createNoteWorkspaceState()
  repo.bindWorkspace(workspace)
  try {
    const pending = repo.fetchNotesForTab('calendar')
    const first = calls.at(-1)
    assert.equal(repo.loading, true)
    workspace.close('calendar')
    assert.equal(first.signal.aborted, true)
    workspace.activate('calendar')
    const next = repo.fetchNotesForTab('calendar')
    const second = calls.at(-1)
    first.resolve({ data: { nodes: [{ id: 7 }], edges: [] } })
    assert.equal(await pending, null)
    assert.deepEqual(repo.getTabNotes('calendar'), [])
    repo.dispose()
    assert.equal(second.signal.aborted, true)
    second.resolve({ data: { nodes: [{ id: 8 }], edges: [] } })
    assert.equal(await next, null)
    assert.equal(repo.getNoteById(8), undefined)
    assert.equal(repo.loading, false)
  } finally { repo.dispose() }
})

test('a write completed after disposal returns its acknowledgement without publishing data', async () => {
  const repo = createNoteRepository()
  const writing = repo.updateNote(9, { title: 'saved' })
  const request = calls.at(-1)
  repo.dispose()
  request.resolve({ data: { id: 9, title: 'saved' } })
  assert.equal((await writing).title, 'saved')
  assert.equal(repo.getNoteById(9), undefined)
})

test('tab data subscribers see merged data and edge deletions across open views', async () => {
  const repo = createNoteRepository()
  const workspace = createNoteWorkspaceState()
  repo.bindWorkspace(workspace)
  workspace.activate('galaxy')
  const snapshots = []
  const stop = repo.subscribeTabData(() => snapshots.push(['galaxy', 'calendar'].map(id => ({
    notes: repo.getTabNotes(id).map(note => note.id), edges: repo.getTabEdges(id).map(edge => edge.id),
  }))))
  try {
    const data = { nodes: [{ id: 7 }, { id: 8 }], edges: [{ id: '7-8', source_id: 7, target_id: 8 }] }
    repo.applyQueryResponseToTab('galaxy', {}, data)
    repo.applyQueryResponseToTab('calendar', {}, data)
    await Promise.resolve()
    assert.deepEqual(snapshots, [[{ notes: [7, 8], edges: ['7-8'] }, { notes: [7, 8], edges: ['7-8'] }]])

    const deleting = repo.deleteEdge(7, 8)
    calls.at(-1).resolve({ data: {} })
    assert.equal(await deleting, true)
    assert.deepEqual(snapshots[1], [{ notes: [7, 8], edges: [] }, { notes: [7, 8], edges: [] }])
    assert.equal(snapshots.length, 2)
  } finally { stop(); repo.dispose() }
})

test('detail subscribers get a stable snapshot and see content-only changes', async () => {
  const repo = createNoteRepository()
  const note = { id: 7, title: 'same summary', content: 'first' }
  const snapshots = []
  const stop = repo.subscribeTabData(() => snapshots.push(repo.getNoteSnapshot(note.id)))
  try {
    repo.applyLocalNoteDraft(note)
    await Promise.resolve()
    assert.equal(snapshots.length, 1)
    assert.equal(repo.getNoteSnapshot(note.id), snapshots[0])
    repo.applyLocalNoteDraft({ ...note, content: 'second' })
    await Promise.resolve()
    assert.equal(snapshots.length, 2)
    assert.equal(repo.getNoteSnapshot(note.id), snapshots[1])
    assert.deepEqual(snapshots.map(snapshot => snapshot.content), ['first', 'second'])
  } finally { stop(); repo.dispose() }
})
