import assert from 'node:assert/strict'
import test from 'node:test'
import { changedQuotaProviders, nextQuotaSnapshot } from './quotaSnapshots.ts'

test('unchanged quota reading does not produce a state update', () => {
  const first = nextQuotaSnapshot(undefined, { balance: 12, points: [1, 2] }, '')
  assert.deepEqual(first, { value: { balance: 12, points: [1, 2] }, error: '' })
  assert.equal(nextQuotaSnapshot(first, { balance: 12, points: [1, 2] }, ''), undefined)
})

test('changed quota reading updates the stored value', () => {
  const previous = nextQuotaSnapshot(undefined, { balance: 12 }, '')
  assert.deepEqual(nextQuotaSnapshot(previous, { balance: 11 }, ''), {
    value: { balance: 11 },
    error: '',
  })
})

test('same failed poll does not repeat an error update', () => {
  const previous = nextQuotaSnapshot(undefined, { balance: 12 }, 'timeout')
  assert.equal(nextQuotaSnapshot(previous, { balance: 12 }, 'timeout'), undefined)
  assert.deepEqual(nextQuotaSnapshot(previous, { balance: 12 }, 'offline'), {
    value: { balance: 12 },
    error: 'offline',
  })
})

test('successful poll clears an existing error for the same value', () => {
  const previous = nextQuotaSnapshot(undefined, { balance: 12 }, 'timeout')
  assert.deepEqual(nextQuotaSnapshot(previous, { balance: 12 }, ''), {
    value: { balance: 12 },
    error: '',
  })
})

test('only providers whose source revision changed are fetched', () => {
  const keys = ['codex', 'openai', 'opencode'] as const
  const known = { codex: 'a', openai: 'b' }
  const next = { codex: 'a', openai: 'b', opencode: 'c' }
  assert.deepEqual(changedQuotaProviders(keys, known, next), ['opencode'])
  assert.deepEqual(changedQuotaProviders(keys, next, { ...next, codex: 'd', openai: 'e' }), ['codex', 'openai'])
  assert.deepEqual(changedQuotaProviders(keys, next, next), [])
})
