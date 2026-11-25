import assert from 'node:assert/strict'
import test from 'node:test'
import { chooseClipAttempts, formatClipRange, rememberClip } from '../src/standard/cluster/view-chan-course/clipSelection.ts'

const item = (id: string, duration = 700) => ({ id, name: `${id}.mp4`, kind: 'video', duration, size: 100 })

test('uses the legacy five-minute windows, five-second overlap and short final window', () => {
  const [last] = chooseClipAttempts([item('long', 700)], [], () => .99)
  assert.equal(last?.start, 590)
  assert.equal(last?.end, 700)
  assert.equal(formatClipRange(last!), '9:50-11:40')
  assert.equal(chooseClipAttempts([item('short', 90)], [], () => .99)[0]?.end, 90)
})

test('drops active downloads and tries previously chosen videos after fresh ones', () => {
  const now = Date.now()
  const inputs = [item('last'), item('fresh'), { ...item('partial'), name: 'clip.mp4.part' },
    { ...item('zero-byte'), size: 0 }, { ...item('new'), modifiedAt: now - 100 }, item('unknown', 0)]
  const attempts = chooseClipAttempts(inputs, ['last'], () => .1, now)
  assert.deepEqual(attempts.map(clip => clip.item.id), ['fresh', 'last'])
  assert.deepEqual(rememberClip(['fresh', 'last'], attempts[0]!), ['last', 'fresh'])
  assert.equal(chooseClipAttempts(Array.from({ length: 100 }, (_, index) => item(String(index))), []).length, 16)
})
