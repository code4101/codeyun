import assert from 'node:assert/strict'
import test from 'node:test'
import { createWriteQueue } from '../src/plugins/modules/project-graph/writeQueue.ts'

/** Mirrors ProjectGraphEditor's write handler against a slow server. */
function host() {
  const enqueue = createWriteQueue()
  let revision = 1, base = 'b1', closed = false
  const calls: { expected: number; base: string; finish: (ok: boolean) => void }[] = []
  const write = (bytes: string) => enqueue(async () => {
    if (closed) throw new Error('编辑器已关闭')
    const saved = await new Promise<{ revision: number; bytes: string }>((resolve, reject) => {
      const expected = revision
      calls.push({ expected, base, finish: ok => ok ? resolve({ revision: expected + 1, bytes }) : reject(new Error('保存失败')) })
    })
    revision = saved.revision; base = saved.bytes
    return saved
  })
  return { write, calls, close: () => { closed = true }, state: () => ({ revision, base }) }
}
const tick = () => new Promise(resolve => setImmediate(resolve))

test('queued saves run one at a time with the previous revision and base', async () => {
  const h = host()
  const first = h.write('b2'), second = h.write('b3')
  await tick()
  assert.equal(h.calls.length, 1)
  h.calls[0]!.finish(true)
  assert.deepEqual(await first, { revision: 2, bytes: 'b2' })
  await tick()
  assert.equal(h.calls.length, 2)
  assert.deepEqual({ expected: h.calls[1]!.expected, base: h.calls[1]!.base }, { expected: 2, base: 'b2' })
  h.calls[1]!.finish(true)
  assert.deepEqual(await second, { revision: 3, bytes: 'b3' })
  assert.deepEqual(h.state(), { revision: 3, base: 'b3' })
})

test('a failed save keeps the committed revision and does not block the next', async () => {
  const h = host()
  const first = h.write('b2'), second = h.write('b3')
  await tick(); h.calls[0]!.finish(false)
  await assert.rejects(first, /保存失败/)
  await tick()
  assert.equal(h.calls[1]!.expected, 1)
  h.calls[1]!.finish(true)
  assert.equal((await second).revision, 2)
})

test('queued saves are not sent after the editor closes', async () => {
  const h = host()
  const first = h.write('b2'), second = h.write('b3')
  await tick(); h.close(); h.calls[0]!.finish(true)
  await first
  await assert.rejects(second, /编辑器已关闭/)
  assert.equal(h.calls.length, 1)
})
