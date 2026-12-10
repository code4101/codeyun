import assert from 'node:assert/strict'
import test from 'node:test'
import { placeTooltip } from './tooltipPlacement.ts'

const viewport = { width: 1000, height: 600 }

test('a tooltip with no room above flips below its trigger', () => {
  const placed = placeTooltip({ left: 300, top: 20, right: 320, bottom: 40 },
    { width: 220, height: 60 }, viewport)
  assert.equal(placed.side, 'bottom')
  assert.equal(placed.top, 46)
})

test('a centered tooltip stays inside the viewport and keeps its arrow on the trigger', () => {
  const placed = placeTooltip({ left: 980, top: 300, right: 1000, bottom: 320 },
    { width: 240, height: 60 }, viewport)
  assert.equal(placed.side, 'top')
  assert.equal(placed.left, 752)
  assert.ok(placed.arrowLeft > 220)
})

test('both edges are clamped when neither side has enough space', () => {
  const placed = placeTooltip({ left: 4, top: 270, right: 24, bottom: 290 },
    { width: 300, height: 590 }, viewport)
  assert.deepEqual([placed.left, placed.top], [8, 8])
  assert.equal(placed.side, 'bottom')
})
