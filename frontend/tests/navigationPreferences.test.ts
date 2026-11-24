import assert from 'node:assert/strict'
import test from 'node:test'
import { createNavigationPreferences } from '../src/features/account/navigationPreferences.ts'

function setup() {
  const requests: Array<{ init: RequestInit; reply: (response: Response) => void }> = []
  const preferences = createNavigationPreferences((_url, init = {}) => new Promise(reply => requests.push({ init, reply })))
  const flush = () => new Promise(resolve => setImmediate(resolve))
  return { requests, preferences, flush }
}

test('renewing the same account keeps loaded settings and uses the new token on future writes', async () => {
  const { requests, preferences, flush } = setup()
  preferences.setAccount({ owner: undefined, generation: 0, token: 'awaiting-profile' })
  assert.equal(requests.length, 0)

  preferences.setAccount({ owner: 1, generation: 0, token: 'first' })
  const hidden = { 'path:/notes/library': '图书馆' }
  requests[0].reply(Response.json(hidden))
  await flush()
  preferences.setAccount({ owner: 1, generation: 0, token: 'renewed' })
  assert.equal(requests.length, 1)
  assert.deepEqual(preferences.getSnapshot().hidden, hidden)

  const change = { key: 'path:/notes/library', title: '图书馆', hidden: false }
  const restoring = preferences.request(change)
  assert.equal(requests[1].init.method, 'PATCH')
  assert.equal(new Headers(requests[1].init.headers).get('Authorization'), 'Bearer renewed')
  assert.deepEqual(JSON.parse(String(requests[1].init.body)), change)
  requests[1].reply(Response.json({}))
  await restoring
  assert.deepEqual(preferences.getSnapshot(), { hidden: {}, busy: false, loaded: true, error: '' })
})

test('account generation changes discard stale preference writes even when the owner ID is reused', async () => {
  const { requests, preferences, flush } = setup()
  preferences.setAccount({ owner: 1, generation: 0, token: 'first' })
  requests[0].reply(Response.json({}))
  await flush()

  const stale = preferences.request({ key: 'node:notes', title: '笔记工具', hidden: true })
  preferences.setAccount({ owner: 1, generation: 1, token: 'new-session' })
  assert.equal(requests[1].init.signal?.aborted, true)
  assert.equal(preferences.getSnapshot().loaded, false)
  assert.equal(preferences.getSnapshot().busy, true)
  requests[1].reply(Response.json({ 'node:notes': '笔记工具' }))
  await stale
  assert.deepEqual(preferences.getSnapshot().hidden, {})
  assert.equal(preferences.getSnapshot().busy, true)

  requests[2].reply(Response.json({ 'node:tools': '综合工具' }))
  await flush()
  assert.deepEqual(preferences.getSnapshot().hidden, { 'node:tools': '综合工具' })
  preferences.setAccount({ owner: undefined, generation: 2, token: null })
  await preferences.request({ key: 'node:tools', title: '综合工具', hidden: false })
  assert.equal(requests.length, 3)
  assert.deepEqual(preferences.getSnapshot(), { hidden: {}, busy: false, loaded: false, error: '' })
})
