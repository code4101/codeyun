import test from 'node:test'
import assert from 'node:assert/strict'
import { createPdfResourceCache } from './pdfResourceCache.ts'

test('resizing/remounting shares OCR and one subscriber cannot cancel another', async () => {
  const read = createPdfResourceCache<number>()
  let calls = 0
  let finish!: (value: number) => void
  const load = () => { calls++; return new Promise<number>(resolve => { finish = resolve }) }
  const controller = new AbortController()
  const first = read('account:revision:30', load, controller.signal)
  const cancelled = assert.rejects(first, { name: 'AbortError' })
  const second = read('account:revision:30', load)
  controller.abort(); finish(42)
  await cancelled
  assert.equal(await second, 42)
  assert.equal(await read('account:revision:30', load), 42)
  assert.equal(calls, 1)
})

test('failed requests retry and different revisions never reuse old OCR', async () => {
  const read = createPdfResourceCache<number>(1)
  await assert.rejects(read('v1', async () => { throw Error('offline') }))
  assert.equal(await read('v1', async () => 1), 1)
  assert.equal(await read('v2', async () => 2), 2)
  assert.equal(await read('v1', async () => 3), 3)
})
