import test from 'node:test'
import assert from 'node:assert/strict'
import { cacheDownloadedPdf } from './pdfDownloadCache.ts'

test('opening a partial PDF never triggers download of unread ranges for caching', async () => {
  let completed!: (info: { length: number }) => void
  const received = new Promise<{ length: number }>(resolve => { completed = resolve })
  let fullDataRequests = 0
  const saved: Uint8Array[] = []
  const data = new Uint8Array([1, 2, 3])
  const pending = cacheDownloadedPdf({
    getDownloadInfo: () => received,
    getData: async () => { fullDataRequests++; return data },
  }, () => true, async bytes => { saved.push(bytes) })
  await Promise.resolve()
  assert.equal(fullDataRequests, 0)
  assert.equal(saved.length, 0)
  completed({ length: 3 })
  await pending
  assert.equal(fullDataRequests, 1)
  assert.deepEqual(saved, [data])
})

test('closed readers and oversized books do not allocate complete binary copies', async () => {
  for (const [current, length] of [[false, 3], [true, 145 * 1024 * 1024]] as const) {
    await cacheDownloadedPdf({
      getDownloadInfo: async () => ({ length }),
      getData: async () => { throw Error('unnecessary allocation') },
    }, () => current, async () => { assert.fail('must not save') })
  }
})

test('switching books while collecting completed bytes cannot populate the old reader cache', async () => {
  let current = true
  await cacheDownloadedPdf({
    getDownloadInfo: async () => ({ length: 3 }),
    getData: async () => { current = false; return new Uint8Array(3) },
  }, () => current, async () => { assert.fail('stale reader') })
})
