import assert from 'node:assert/strict'
import test from 'node:test'
import type { NoteNode } from '../src/api/noteRepository.ts'
import { applyEditableNoteSnapshot, createEditableNoteSnapshot } from '../src/features/notes/noteAutoSave.ts'
import { createNoteEditorPersistence, type NoteConflictRequest } from '../src/features/notes/noteEditorPersistence.ts'

function pending<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}

function note(id: number, title = String(id)): NoteNode {
  return { id, title, content: '', version: 1, weight: 1, private_level: 0, created_at: 1, updated_at: 1, start_at: 1 }
}

function editor(chooseConflict: (request: NoteConflictRequest) => Promise<boolean> = async () => false) {
  let current: NoteNode | undefined
  const applied: string[] = []
  const saved: string[] = []
  const persistence = createNoteEditorPersistence({
    getSnapshot: () => createEditableNoteSnapshot(current), getNote: () => current, normalize: value => value,
    apply(snapshot, source) {
      const base = source ?? current
      assert.ok(base)
      current = applyEditableNoteSnapshot(base, snapshot)
      applied.push(snapshot.id)
    },
    onSwitch(value) { current = value }, onSaved() { saved.push(String(current?.id)) },
    onDraft() {}, onDirty() {}, onCleanLoad() {}, captureBody() {},
    chooseConflict, onExpiredDraft() {}, onServerChosen() {}, onError() {},
  })
  return {
    persistence, applied, saved, current: () => current,
    edit(title: string) {
      current = { ...current!, title }
      persistence.markDirty(createEditableNoteSnapshot(current)!, { delayMs: 60_000 })
    },
  }
}

test('the newest navigation wins while the previous document saves', async () => {
  const view = editor()
  const write = pending<NoteNode>()
  const sent: number[] = []
  const { persistence } = view
  try {
    await persistence.receive(note(1), { save: async (value, patch, expected) => {
      sent.push(value.id)
      assert.deepEqual(patch, { title: 'local' })
      assert.deepEqual(expected, { title: '1' })
      return write.promise
    } })
    view.edit('local')
    const second = persistence.receive(note(2))
    const third = persistence.receive(note(3))
    write.resolve(note(1, 'local'))
    await Promise.all([second, third])
    assert.deepEqual(sent, [1])
    assert.deepEqual(view.applied, ['1', '3'])
    assert.deepEqual(view.saved, [])
    assert.equal(view.current()?.id, 3)
  } finally { persistence.dispose() }
})

test('a conflict choice from a closed document cannot overwrite the current one', async () => {
  const entered = pending<void>()
  const choice = pending<boolean>()
  const view = editor(async request => {
    assert.equal(request.kind, 'save')
    assert.deepEqual(request.fields, ['title'])
    entered.resolve()
    return choice.promise
  })
  const { persistence } = view
  try {
    await persistence.receive(note(1), { save: async () => ({ kind: 'conflict', latestNote: note(1, 'remote') }) })
    view.edit('local')
    const saving = persistence.flush()
    await entered.promise
    await persistence.receive(note(2))
    choice.resolve(false)
    assert.equal(await saving, false)
    assert.deepEqual(view.applied, ['1', '2'])
    assert.equal(view.current()?.id, 2)
  } finally { persistence.dispose() }
})

test('a permission downgrade cancels a queued write and applies the read-only note', async () => {
  const view = editor()
  const { persistence } = view
  let writes = 0
  const save = async () => { writes += 1 }
  try {
    await persistence.receive(note(1), { save })
    view.edit('local')
    await persistence.receive({ ...note(1), can_edit: false }, { save })
    view.edit('blocked')
    assert.equal(await persistence.flush(), true)
    assert.equal(writes, 0)
    assert.equal(view.current()?.can_edit, false)
    assert.equal(persistence.hasUnsavedChanges(), false)
  } finally { persistence.dispose() }
})

test('a late response cannot clear a newer draft after reopening the same document', async () => {
  const drafts = new Map<string, string>()
  const storage = {
    getItem: (key: string) => drafts.get(key) ?? null,
    setItem: (key: string, value: string) => { drafts.set(key, value) },
    removeItem: (key: string) => { drafts.delete(key) },
  }
  const globals = { window: Object.assign(new EventTarget(), { localStorage: storage }), document: new EventTarget(), localStorage: storage }
  const originals = Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)] as const)
  for (const [key, value] of Object.entries(globals)) Object.defineProperty(globalThis, key, { configurable: true, value })
  const view = editor()
  const { persistence } = view
  const write = pending<NoteNode>()
  try {
    await persistence.receive(note(1), { save: async () => write.promise })
    view.edit('old local edit')
    const saving = persistence.flush()
    await persistence.receive({ ...note(1), can_edit: false })
    await persistence.receive(note(1))
    view.edit('new local edit')
    write.resolve(note(1, 'old local edit'))
    await saving
    const [draft] = drafts.values()
    assert.equal(JSON.parse(draft!).snapshot.title, 'new local edit')
    assert.equal(view.current()?.title, 'new local edit')
    assert.equal(persistence.hasUnsavedChanges(), true)
  } finally {
    persistence.dispose()
    for (const [key, descriptor] of originals) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else Reflect.deleteProperty(globalThis, key)
    }
  }
})
