import assert from 'node:assert/strict'
import test from 'node:test'
import { startAccessContextRecovery } from '../src/features/access/accessContextRecovery.ts'

function harness() {
  const host = new EventTarget()
  host.document = Object.assign(new EventTarget(), { visibilityState: 'visible' })
  const timers = new Map()
  let id = 0
  host.setTimeout = (callback, delay) => { timers.set(++id, { callback, delay }); return id }
  host.clearTimeout = id => timers.delete(id)
  return { host, timers, tick: async () => {
    const [key, timer] = timers.entries().next().value
    timers.delete(key)
    await timer.callback()
  } }
}
const flush = () => new Promise(resolve => setImmediate(resolve))

test('failed navigation context retries with backoff, then stops after recovery', async () => {
  const h = harness()
  let calls = 0, ready = false
  const stop = startAccessContextRecovery({ needsRecovery: () => !ready, reload: async () => {
    if (++calls < 3) throw new Error('temporary network failure')
    ready = true
  } }, h.host)
  await flush()
  assert.equal([...h.timers.values()][0].delay, 1000)
  await h.tick()
  assert.equal([...h.timers.values()][0].delay, 2000)
  await h.tick()
  assert.equal(calls, 3)
  assert.equal(h.timers.size, 0)
  h.host.dispatchEvent(new Event('online'))
  assert.equal(calls, 3)
  stop()
})

test('network recovery retries immediately, without duplicates; unmount cancels further work', async () => {
  const h = harness()
  let calls = 0, finish
  const stop = startAccessContextRecovery({ needsRecovery: () => true, reload: () => {
    calls++
    return new Promise(resolve => { finish = resolve })
  } }, h.host)
  h.host.dispatchEvent(new Event('online'))
  assert.equal(calls, 1)
  finish()
  await flush()
  h.host.dispatchEvent(new Event('online'))
  assert.equal(calls, 2)
  stop()
  finish()
  await flush()
  h.host.document.dispatchEvent(new Event('visibilitychange'))
  assert.equal(calls, 2)
  assert.equal(h.timers.size, 0)
})
