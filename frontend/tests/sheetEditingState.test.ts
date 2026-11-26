import assert from 'node:assert/strict'
import test from 'node:test'
import { createSheetEditHistory } from '../src/standard/notes/components/sheetEditHistory.ts'
import { isSheetDraftForPage, readSheetDraft, sheetDraftKeys } from '../src/standard/notes/components/sheetDraft.ts'
import { getSaveClientInstanceId } from '../src/utils/saveMutationIdentity.ts'

test('bounded sheet snapshots undo and redo without falling through to native edits', () => {
  let value = 'a'
  const nativeCalls: string[] = []
  const history = createSheetEditHistory({
    limit: 2,
    capture: () => ({ value }),
    restore: snapshot => { value = snapshot.value },
    getNativeHistory: () => ({
      isUndoAvailable: () => true,
      undo: () => nativeCalls.push('undo'),
    }),
  })
  for (const next of ['b', 'c', 'd']) {
    history.push(history.capture(), true)
    value = next
  }
  assert.equal(history.undo(), true)
  assert.equal(value, 'c')
  assert.equal(history.undo(), true)
  assert.equal(value, 'b')
  assert.equal(history.undo(), true)
  assert.deepEqual(nativeCalls, ['undo'])
  assert.equal(history.redo(), true)
  assert.equal(value, 'c')
  history.push(history.capture(), true)
  value = 'different branch'
  assert.equal(history.redo(), false)
  assert.equal(history.undo(), true)
  assert.equal(value, 'c')
})

test('legacy drafts recover on the same coordinates before upgrading the storage key', () => {
  const current = { paginationEnabled: true, page: 2, pageSize: 3, rowOffset: 3, loadedRowCount: 3, rowIndexes: [3, 4, 5] }
  const keys = sheetDraftKeys(301, 2, 3, 'tab/session')
  assert.equal(keys.scoped, 'notes.sheet.301.page.2.size.3.draft.v3.client.tab%2Fsession')
  const legacy = JSON.stringify({
    updatedAt: 1700000000, sheetVersion: '7', title: ' 工作簿 ', document: ['保留', '末行'],
    pageState: { ...current, loadedRowCount: 2, rowIndexes: [3, 5], deletedRowIndexes: [4, 4] },
  })
  const entries = new Map([[keys.legacy, legacy]])
  const storage = {
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => { entries.set(key, value) },
    removeItem: (key: string) => { entries.delete(key) },
  }
  const draft = readSheetDraft(storage, keys, current, (document, rowOffset) => ({ document, rowOffset }))
  assert.equal(draft?.updatedAt, 1700000000000)
  assert.equal(draft?.sheetVersion, 7)
  assert.deepEqual(draft?.document, { document: ['保留', '末行'], rowOffset: 3 })
  assert.equal(isSheetDraftForPage(draft?.pageState ?? null, current), true)
  assert.equal(isSheetDraftForPage(draft?.pageState ?? null, { ...current, rowIndexes: [3, 5, 6] }), false)
  assert.equal(entries.get(keys.scoped), legacy)
  assert.equal(entries.has(keys.legacy), false)

  entries.delete(keys.scoped)
  entries.set(keys.legacy, legacy)
  const restrictedStorage = { ...storage, setItem: () => { throw new Error('quota') } }
  assert.throws(() => readSheetDraft(restrictedStorage, keys, current, document => document), /quota/)
  assert.equal(entries.get(keys.legacy), legacy)
})

test('a denied session storage getter still allows a stable identity for the tab', () => {
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', {
    configurable: true,
    value: { get sessionStorage() { throw new Error('Storage access denied') } },
  })
  try {
    const id = getSaveClientInstanceId()
    assert.match(id, /^page-.+/)
    assert.equal(getSaveClientInstanceId(), id)
  } finally {
    if (previous) Object.defineProperty(globalThis, 'window', previous)
    else Reflect.deleteProperty(globalThis, 'window')
  }
})
