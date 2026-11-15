import assert from 'node:assert/strict'
import test from 'node:test'
import { createReaderWheelTurn } from './readerWheelTurn.ts'

test('a mouse notch turns forward or backward', () => {
  const wheel = createReaderWheelTurn()
  assert.equal(wheel.push(100, 0), 1)
  assert.equal(wheel.push(-100, 500), -1)
})
test('small touchpad deltas accumulate before a turn', () => {
  const wheel = createReaderWheelTurn()
  assert.equal(wheel.push(20, 0), 0)
  assert.equal(wheel.push(20, 20), 0)
  assert.equal(wheel.push(10, 40), 1)
})
test('momentum cannot flip multiple spreads, even after the cooldown', () => {
  const wheel = createReaderWheelTurn()
  assert.equal(wheel.push(100, 0), 1)
  for (let now = 20; now < 1200; now += 20) assert.equal(wheel.push(10, now), 0)
  assert.equal(wheel.push(100, 1500), 1)
})
test('quick repeated notches are limited and later gestures remain usable', () => {
  const wheel = createReaderWheelTurn()
  assert.equal(wheel.push(100, 0), 1)
  assert.equal(wheel.push(100, 200), 0)
  assert.equal(wheel.push(100, 500), 1)
})
test('a direction change drops residual movement, and reentry resets the gate', () => {
  const wheel = createReaderWheelTurn()
  assert.equal(wheel.push(30, 0), 0)
  assert.equal(wheel.push(-30, 20), 0)
  assert.equal(wheel.push(-20, 40), -1)
  wheel.reset()
  assert.equal(wheel.push(100, 50), 1)
})
