import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const { outputFiles } = await build({
  entryPoints: [fileURLToPath(new URL('../src/standard/library/library/readerNotesSession.ts', import.meta.url))],
  bundle: true, write: false, format: 'esm',
})
const { createReaderNotesSession } = await import(`data:text/javascript;base64,${Buffer.from(outputFiles[0].text).toString('base64')}`)
const chapter = { resource_type: 'rich-text', resource_id: 'a', chapter_id: 'one' }
const next = { ...chapter, chapter_id: 'two' }
const key = 'codeyun.reading-note:7:["rich-text","a","one"]'
const tick = () => new Promise(resolve => setImmediate(resolve))

function fixture(overrides = {}, stored = new Map()) {
  const requests = []
  const session = createReaderNotesSession({
    read: async scope => ({ ...scope, content: '', revision: 0 }),
    write: (page, signal) => new Promise(resolve => requests.push({ page, signal, respond: () => resolve({ ...page, revision: page.revision + 1 }) })),
    debounceMs: 0,
    storage: { getItem: name => stored.get(name), setItem: (name, value) => stored.set(name, value), removeItem: name => stored.delete(name) },
    ...overrides,
  })
  return { session, requests, stored, snapshot: session.getSnapshot }
}

test('in-flight edits save in revision order and switching sections keeps the original scope', async () => {
  const { session, requests, stored, snapshot } = fixture()
  await session.select(7, chapter)
  session.edit('第一次')
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.deepEqual(requests[0].page, { ...chapter, content: '第一次', revision: 0 })
  session.edit('第二次')
  await session.select(7, next)
  assert.equal(snapshot().content, '')
  requests[0].respond()
  await tick()
  assert.deepEqual(requests[1].page, { ...chapter, content: '第二次', revision: 1 })
  requests[1].respond()
  await tick()
  assert.equal(stored.has(key), false)
  assert.equal(snapshot().content, '')
  session.dispose()
})

test('older drafts never overwrite a newer revision and only explicit reload discards them', async () => {
  const stored = new Map([[key, JSON.stringify({ content: '旧草稿', revision: 1 })]])
  const { session, requests, snapshot } = fixture({ read: async scope => ({ ...scope, content: '服务器较新版本', revision: 2 }) }, stored)
  await session.select(7, chapter)
  assert.equal(snapshot().content, '旧草稿')
  assert.equal(snapshot().conflict, true)
  await session.retry()
  assert.equal(requests.length, 0)
  assert.equal(stored.has(key), true)
  await session.reload()
  assert.equal(snapshot().content, '服务器较新版本')
  assert.equal(stored.has(key), false)
  session.dispose()
})

test('logout aborts pending reads and saves without exposing or deleting another account draft', async () => {
  let pendingRead
  const { session, requests, stored, snapshot } = fixture({ read: (scope, signal) => scope.chapter_id === 'one'
    ? Promise.resolve({ ...scope, content: '', revision: 0 })
    : new Promise(resolve => { pendingRead = { signal, resolve } }) })
  await session.select(7, chapter)
  session.edit('私有草稿')
  const reading = session.select(7, next)
  await tick()
  await session.select(undefined, undefined)
  assert.equal(pendingRead.signal.aborted, true)
  assert.equal(requests[0].signal.aborted, true)
  pendingRead.resolve({ ...next, content: '旧账号的内容', revision: 2 })
  await reading
  requests[0].respond()
  await tick()
  assert.equal(snapshot().content, '')
  assert.equal(snapshot().key, '')
  assert.equal(JSON.parse(stored.get(key)).content, '私有草稿')
  session.dispose()
})
