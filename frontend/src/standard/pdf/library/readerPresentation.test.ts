import assert from 'node:assert/strict'
import test from 'node:test'
import { spreadStart, turnSpread } from './readerPresentation.ts'

test('separately loaded reader modules share the presentation injection key', async () => {
  const first = await import(new URL('./readerPresentation.ts?workspace', import.meta.url).href)
  const second = await import(new URL('./readerPresentation.ts?pdf', import.meta.url).href)
  assert.equal(first.readerPresentationKey, second.readerPresentationKey)
})

test('switching to facing pages retains both odd and even current pages', () => {
  assert.deepEqual([1, 2, 3, 4, 5].map(page => spreadStart(page - 1, 2) + 1), [1, 1, 3, 3, 5])
})
test('turning from either side of a spread advances to the next spread', () => {
  assert.equal(turnSpread(1, 5, 1, 2), 3)
  assert.equal(turnSpread(2, 5, 1, 2), 3)
  assert.equal(turnSpread(4, 5, -1, 2), 1)
})
test('last odd page remains reachable and boundary turns remain in range', () => {
  assert.equal(turnSpread(3, 5, 1, 2), 5)
  assert.equal(turnSpread(5, 5, 1, 2), 5)
  assert.equal(turnSpread(1, 5, -1, 2), 1)
  assert.equal(turnSpread(1, 1, 1, 2), 1)
})
test('single page turns remain sequential, including narrow screens', () => {
  assert.equal(turnSpread(2, 5, 1, 1), 3)
  assert.equal(turnSpread(2, 5, -1, 1), 1)
})
