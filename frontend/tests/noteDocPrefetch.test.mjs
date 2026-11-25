import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const out = await build({ entryPoints: [path.join(frontend, 'src/features/notes/noteDocPrefetch.ts')], bundle: true, write: false, format: 'esm', platform: 'node', external: ['@/api/noteDocuments'] })
const { createDocumentPrefetch, PREFETCH_TTL_MS } = await import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString('base64')}`)

test('an in-flight prefetched document is shared once and expires', async () => {
  let clock = 0, calls = 0
  const cache = createDocumentPrefetch(async ref => { calls++; return { ref, version: calls } }, () => clock)
  cache.prefetch('7'); cache.prefetch('7')
  assert.equal(calls, 1, 'hovering again does not refetch')
  assert.deepEqual(await cache.take('7'), { ref: '7', version: 1 })
  assert.equal(cache.take('7'), undefined, 'consumed: the editor fetches fresh next time')
  cache.prefetch('8'); clock += PREFETCH_TTL_MS + 1
  assert.equal(cache.take('8'), undefined, 'stale entries are not used')
  cache.prefetch('9'); cache.invalidate('9')
  assert.equal(cache.take('9'), undefined)
})

test('a settled hover result cannot authorize a later open', async () => {
  const cache = createDocumentPrefetch(async () => ({ privateBody: 'previously readable' }))
  cache.prefetch('1')
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(cache.take('1'), undefined)
})

test('a failed prefetch is not cached', async () => {
  let fail = true
  const cache = createDocumentPrefetch(async () => { if (fail) throw new Error('offline'); return { ok: true } })
  cache.prefetch('1'); await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(cache.take('1'), undefined)
  fail = false; cache.prefetch('1')
  assert.deepEqual(await cache.take('1'), { ok: true })
})
