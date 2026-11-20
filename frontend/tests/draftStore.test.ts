import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createDraftStore, DRAFT_TTL_MS } from '../src/features/collaboration/draftStore.ts'

function memory(): Storage {
  const map = new Map<string, string>()
  return { get length() { return map.size }, key: i => [...map.keys()][i] ?? null, getItem: k => map.get(k) ?? null,
    setItem: (k, v) => { map.set(k, String(v)) }, removeItem: k => { map.delete(k) }, clear: () => map.clear() } as Storage
}

test('two open tabs keep separate drafts; neither adopts the other', () => {
  const local = memory(); let clock = 1_000_000
  const a = createDraftStore('g1', 'tabA', local, () => clock), b = createDraftStore('g1', 'tabB', local, () => clock)
  a.read(); b.read()
  a.write({ working: 'A' }); b.write({ working: 'B' })
  assert.equal(createDraftStore('g1', 'tabA', local, () => clock).read<any>()?.working, 'A')
  assert.equal(createDraftStore('g1', 'tabB', local, () => clock).read<any>()?.working, 'B')
})

test('a new tab adopts the newest draft a closed tab of the same graph left, then it is gone', () => {
  const local = memory(); let clock = 1_000_000
  const old = createDraftStore('g1', 'old', local, () => clock); old.read(); old.write({ working: 'older' })
  clock += 1000
  const closed = createDraftStore('g1', 'closed', local, () => clock); closed.read(); closed.write({ working: 'newest' }); closed.leave()
  createDraftStore('g2', 'other', local, () => clock).write({ working: 'another graph' })
  clock += 100_000  // 'old' stopped beating long ago
  const fresh = createDraftStore('g1', 'fresh', local, () => clock)
  assert.equal(fresh.read<any>()?.working, 'newest')
  assert.equal(local.getItem('g1#closed'), null, 'adopted draft removed from the closed tab')
  assert.ok(local.getItem('g1#fresh'))
})

test('drafts older than a week are swept on start', () => {
  const local = memory(); let clock = 1_000_000
  createDraftStore('g1', 'gone', local, () => clock).write({ working: 'stale' })
  clock += DRAFT_TTL_MS + 1
  assert.equal(createDraftStore('g1', 'new', local, () => clock).read(), undefined)
  assert.equal(local.getItem('g1#gone'), null)
})
