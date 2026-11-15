import assert from 'node:assert/strict'
import { test } from 'node:test'
import { opencodeBaselinePace } from './opencodePaces.ts'

const history = (remaining_percent: number) => ({
  points: [{ at: '2026-11-14T13:00:00Z', remaining_percent }],
  reset_at: '2026-11-14T18:00:00Z',
})

test('weekly and 5h baselines use full capacities regardless of measured remaining', () => {
  for (const remaining of [0, 21, 70, 100]) {
    assert.equal(opencodeBaselinePace('rolling', history(remaining))?.startValue, 20)
    assert.equal(opencodeBaselinePace('weekly', history(remaining))?.startValue, 50)
    assert.equal(opencodeBaselinePace('weekly', history(remaining))?.endValue, 0)
  }
  assert.equal(opencodeBaselinePace('monthly', history(1)), null)
})

test('reference spans the whole cycle and does not require any usage samples', () => {
  const data = { reset_at: '2026-11-16T00:00:00Z' }
  const rolling = opencodeBaselinePace('rolling', data)!
  const weekly = opencodeBaselinePace('weekly', data)!
  assert.equal(rolling.startAt, '2026-11-15T19:00:00.000Z')
  assert.equal(weekly.startAt, '2026-11-09T00:00:00.000Z')
  assert.equal(weekly.endAt, data.reset_at)
  assert.ok(weekly.startValue > rolling.startValue)
  assert.equal(opencodeBaselinePace('rolling', { reset_at: '' }), null)
  assert.equal(opencodeBaselinePace('rolling', { reset_at: 'invalid' }), null)
})

test('changing actual usage or observation time cannot change the reference', () => {
  const first = history(100)
  const later = { ...history(0), points: [{ at: '2026-11-14T17:00:00Z', remaining_percent: 0 }] }
  for (const id of ['rolling', 'weekly']) {
    assert.deepEqual(opencodeBaselinePace(id, first), opencodeBaselinePace(id, later))
  }
})
