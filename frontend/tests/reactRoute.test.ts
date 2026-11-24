import assert from 'node:assert/strict'
import test from 'node:test'
import { loadedReactRoute, loadReactRoute } from '../src/router/reactRoute.ts'

test('React route preload shares in-flight work and permits retry after a rejected import', async () => {
  let attempts = 0
  const Screen = () => null
  const loader = async () => {
    if (++attempts === 1) throw new Error('asset unavailable')
    return { default: Screen }
  }
  const first = loadReactRoute(loader)
  assert.equal(first, loadReactRoute(loader))
  await assert.rejects(first, /asset unavailable/)
  assert.throws(() => loadedReactRoute(loader), /尚未加载/)
  assert.equal(await loadReactRoute(loader), Screen)
  assert.equal(loadedReactRoute(loader), Screen)
  assert.equal(await loadReactRoute(loader), Screen)
  assert.equal(attempts, 2)
})
