import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const compiled = await build({ entryPoints: [path.join(frontend, 'src/standard/library/library/readerQaSession.ts')],
  bundle: true, write: false, format: 'esm' })
const { createReaderQaSession } = await import('data:text/javascript;base64,' + Buffer.from(compiled.outputFiles[0].text).toString('base64'))
const nextTick = () => new Promise(resolve => setImmediate(resolve))

async function mount({ persisted = new Map(), storage = new Map(), userId = 1, saveFailure = false } = {}) {
  const context = { owner: userId, resourceType: 'rich-text', resourceId: 'a', chapterId: 'one', chapterTitle: '第一章' }
  const key = scope => JSON.stringify([context.owner, scope.resource_type, scope.resource_id])
  const pending = []
  const session = createReaderQaSession({
    storage: { getItem: name => storage.get(name), setItem: (name, value) => storage.set(name, value) },
    fetch: async scope => structuredClone(persisted.get(key(scope)) ?? { ...scope, turns: [], revision: 0 }),
    save: async page => {
      if (saveFailure) throw new Error('save failed')
      const saved = { ...page, revision: page.revision + 1 }
      persisted.set(key(page), structuredClone(saved))
      return saved
    },
    ask: (payload, signal) => new Promise((resolve, reject) => pending.push({ payload, signal, resolve, reject })),
  })
  await session.setContext({ ...context })
  return { session, pending, snapshot: session.getSnapshot, change(patch) {
    Object.assign(context, patch)
    return session.setContext({ ...context })
  } }
}

const answer = { answer: '回答[1]', model: 'flash', sources: [{ number: 1, title: '第一章', chapter_id: 'one', page: null }],
  context: { location: '第一章', warnings: [], characters: 10 } }

test('uses latest chapter, keeps completed same-book history, blocks duplicate sends', async () => {
  const view = await mount()
  const { session, pending } = view
  session.setQuestion('问题1')
  const first = session.send()
  await session.send()
  assert.equal(pending.length, 1)
  assert.equal(pending[0].payload.chapter_id, 'one')
  pending[0].resolve(answer); await first
  await view.change({ chapterId: 'two', chapterTitle: '第二章' })
  assert.equal(view.snapshot().turns.length, 2)
  session.setQuestion('问题2')
  const second = session.send()
  assert.equal(pending[1].payload.chapter_id, 'two')
  assert.equal(pending[1].payload.history.length, 2)
  pending[1].resolve(answer); await second
  session.dispose()
})

test('changing chapter cancels pending answer and changing books clears history', async () => {
  const view = await mount()
  const { session, pending } = view
  session.setQuestion('旧问题')
  const first = session.send()
  await view.change({ chapterId: 'two' })
  assert.equal(pending[0].signal.aborted, true)
  pending[0].resolve(answer); await first
  assert.equal(view.snapshot().turns.length, 0)
  assert.equal(view.snapshot().question, '旧问题')
  session.setQuestion('新问题')
  const second = session.send()
  await view.change({ resourceId: 'b' })
  pending[1].resolve(answer); await second
  assert.equal(view.snapshot().turns.length, 0)
  assert.equal(view.snapshot().question, '')
  session.dispose()
})

test('account changes and clearing discard pending replies; failure retry does not duplicate question', async () => {
  const view = await mount()
  const { session, pending } = view
  session.setQuestion('问题')
  const first = session.send()
  pending[0].reject(new Error('network')); await first
  assert.equal(view.snapshot().turns.length, 0)
  assert.equal(view.snapshot().question, '问题')
  const second = session.send(true)
  assert.equal(pending[1].payload.history.length, 0)
  await view.change({ owner: 2 })
  assert.equal(pending[1].signal.aborted, true)
  pending[1].resolve(answer); await second
  assert.equal(view.snapshot().turns.length, 0)
  session.setQuestion('再问')
  const third = session.send()
  session.clear()
  pending[2].resolve(answer); await third
  assert.equal(view.snapshot().turns.length, 0)
  session.dispose()
})

test('completed questions, sources and locations survive reopening; clear is persistent', async () => {
  const persisted = new Map(), storage = new Map()
  const first = await mount({ persisted, storage })
  first.session.setQuestion('持久化问题')
  const sent = first.session.send()
  first.pending[0].resolve(answer); await sent; await nextTick()
  first.session.dispose()
  const remote = await mount({ persisted })
  assert.equal(remote.snapshot().turns.length, 2, '另一设备没有本地副本，也可从服务器恢复')
  remote.session.dispose()
  const second = await mount({ persisted, storage })
  assert.equal(second.snapshot().turns.length, 2)
  assert.equal(second.snapshot().turns[0].content, '持久化问题')
  assert.equal(second.snapshot().turns[1].result.sources[0].chapter_id, 'one')
  assert.equal(second.snapshot().turns[1].location, '第一章')
  second.session.clear(); await nextTick(); second.session.dispose()
  const third = await mount({ persisted, storage })
  assert.equal(third.snapshot().turns.length, 0)
  third.session.dispose()
})

test('draft survives failed save and is isolated by book and account', async () => {
  const storage = new Map()
  const first = await mount({ storage, saveFailure: true })
  first.session.setQuestion('保留问题')
  const sent = first.session.send()
  first.pending[0].resolve(answer); await sent; await nextTick()
  assert.match(first.snapshot().historyError, /保存失败/)
  first.session.setQuestion('未发送草稿')
  first.session.dispose()
  const second = await mount({ storage })
  assert.equal(second.snapshot().turns.length, 2)
  assert.equal(second.snapshot().question, '未发送草稿')
  await second.change({ resourceId: 'b' })
  assert.equal(second.snapshot().turns.length, 0)
  second.session.dispose()
  const third = await mount({ storage, userId: 2 })
  assert.equal(third.snapshot().turns.length, 0)
  assert.equal(third.snapshot().question, '')
  third.session.dispose()
})

test('conflicting local draft is preserved until user explicitly adopts server history', async () => {
  const scope = { resource_type: 'rich-text', resource_id: 'a' }
  const persisted = new Map([[JSON.stringify([1, 'rich-text', 'a']), { ...scope, revision: 2,
    turns: [{ role: 'user', content: '服务器问题', location: '章节' }] }]])
  const storage = new Map([[`codeyun.reader-qa:${JSON.stringify([1, 'rich-text', 'a'])}`, JSON.stringify({ revision: 1,
    turns: [{ role: 'user', content: '本地问题', location: '章节' }], question: '' })]])
  const view = await mount({ persisted, storage })
  const { session, pending } = view
  assert.equal(view.snapshot().turns[0].content, '本地问题')
  assert.match(view.snapshot().historyError, /其他窗口/)
  session.setQuestion('不能带着冲突继续发送')
  await session.send()
  assert.equal(pending.length, 0)
  await session.reload()
  assert.equal(view.snapshot().turns[0].content, '服务器问题')
  assert.equal(view.snapshot().historyError, '')
  session.dispose()
})

test('logout aborts a pending history refresh and ignores its eventual result', async () => {
  const pending = []
  const session = createReaderQaSession({
    storage: { getItem: () => null, setItem: () => {} },
    fetch: (scope, signal) => new Promise(resolve => pending.push({ scope, signal, resolve })),
    save: () => assert.fail('logged-out session must not save'),
    ask: () => assert.fail('logged-out session must not ask'),
  })
  const context = { owner: 1, resourceType: 'pdf', resourceId: '4', page: 3 }
  const reading = session.setContext(context)
  await nextTick()
  await session.setContext({ ...context, owner: undefined })
  assert.equal(pending[0].signal.aborted, true)
  pending[0].resolve({ ...pending[0].scope, revision: 1, turns: [{ role: 'assistant', location: '第 3 页', content: '私有回答' }] })
  await reading
  assert.deepEqual(session.getSnapshot().turns, [])
  assert.equal(session.getSnapshot().loading, false)
  session.dispose()
})
