import assert from 'node:assert/strict'
import { test } from 'node:test'
import { opencodeRemainingPace } from './opencodePaces.ts'

const history = (remaining_percent: number) => ({
  points: [{ at: '2026-11-14T13:00:00Z', remaining_percent }],
  reset_at: '2026-11-14T18:00:00Z',
})

test('independent window percentages use monthly capacity on the shared axis', () => {
  // User screenshot: 5h 100%, weekly 23%, monthly 1%. The first two
  // must plot at 20% and 11.5%, never at 100% and 23% of monthly capacity.
  assert.equal(opencodeRemainingPace('rolling', history(100))?.startValue, 20)
  assert.equal(opencodeRemainingPace('weekly', history(23))?.startValue, 11.5)
  assert.equal(opencodeRemainingPace('rolling', history(70))?.startValue, 14)
  assert.equal(opencodeRemainingPace('weekly', history(0))?.startValue, 0)
  assert.equal(opencodeRemainingPace('monthly', history(1)), null)
})

test('reference uses the latest real sample and skips unknown reset times', () => {
  const data = history(100)
  data.points.unshift({ at: '2026-11-14T12:00:00Z', remaining_percent: 20 })
  assert.equal(opencodeRemainingPace('rolling', data)?.startValue, 20)
  assert.equal(opencodeRemainingPace('rolling', { ...data, reset_at: '' }), null)
  assert.equal(opencodeRemainingPace('rolling', { ...data, reset_at: data.points[1]!.at }), null)
})
