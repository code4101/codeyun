import assert from 'node:assert/strict'
import test from 'node:test'
import { createMemoryHistory, createRouter } from 'vue-router'
import { installNavigationPending, pendingNavigation } from '../src/router/navigationPending.ts'

test('pending navigation follows the latest route and clears on completion and failure', async () => {
  let release!: () => void
  const slow = new Promise<void>(resolve => { release = resolve })
  let releaseNext!: () => void
  const next = new Promise<void>(resolve => { releaseNext = resolve })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: {} },
      { path: '/slow', component: () => slow.then(() => ({ default: {} })) },
      { path: '/next', component: () => next.then(() => ({ default: {} })) },
      { path: '/error', component: () => Promise.reject(new Error('load failed')) },
    ],
  })
  installNavigationPending(router)
  await router.push('/')
  const first = router.push('/slow')
  await new Promise(resolve => setTimeout(resolve, 0))
  assert.equal(pendingNavigation.value?.path, '/slow')
  const second = router.push('/next')
  await new Promise(resolve => setTimeout(resolve, 0))
  release()
  await first
  assert.equal(pendingNavigation.value?.path, '/next')
  releaseNext()
  await second
  assert.equal(pendingNavigation.value, null)
  await assert.rejects(router.push('/error'), /load failed/)
  assert.equal(pendingNavigation.value, null)
})
