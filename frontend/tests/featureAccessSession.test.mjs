import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

test('superusers honor effective feature decisions instead of bypassing them', async () => {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
  const compiled = await build({
    stdin: { contents: `export { createFeatureAccessSession, readFeatureAccess } from './src/features/access/featureAccessSession'`, resolveDir: root },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
    plugins: [{ name: 'api-stubs', setup(builder) {
      builder.onResolve({ filter: /^@\// }, args => ({ path: args.path, namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: 'export const fetchAccessContext = async () => ({ subject: { is_superuser: true }, flat_items: { home: { effective_value: true }, legacy: { effective_value: false } } }); export const fetchAccessContextRevision = async () => null',
      }))
    } }],
  })
  const require = createRequire(path.join(root, 'package.json'))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(require, module, module.exports)
  const { createFeatureAccessSession, readFeatureAccess } = module.exports
  const session = createFeatureAccessSession(null)
  await session.ensureVerified()
  const access = readFeatureAccess(session.getSnapshot())
  assert.equal(access.isVerified, true)
  assert.equal(access.isAllowed('home'), true)
  assert.equal(access.isAllowed('legacy'), false)
  assert.equal(access.isAllowed('unknown'), false)
  session.dispose()
})

test('account switches isolate pending contexts and cached roles', async t => {
  const entries = new Map()
  globalThis.window = { localStorage: {
    setItem: (key, value) => entries.set(key, value),
    getItem: key => entries.get(key) ?? null,
    removeItem: key => entries.delete(key),
  } }
  t.after(() => { delete globalThis.window })
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
  const compiled = await build({
    stdin: { contents: `export { createFeatureAccessSession, readFeatureAccess } from './src/features/access/featureAccessSession';
      export { requests, revisions } from '@/api/access'`, resolveDir: root },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
    plugins: [{ name: 'session-stubs', setup(builder) {
      builder.onResolve({ filter: /^@\// }, args => ({ path: args.path, namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: `export const requests = [], revisions = [];
          export const fetchAccessContext = () => new Promise(resolve => requests.push(resolve));
          export const fetchAccessContextRevision = () => new Promise((resolve, reject) => revisions.push({ resolve, reject }));`,
      }))
    } }],
  })
  const require = createRequire(path.join(root, 'package.json'))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(require, module, module.exports)
  const { createFeatureAccessSession, readFeatureAccess, requests, revisions } = module.exports
  let store = createFeatureAccessSession('admin')
  const access = () => readFeatureAccess(store.getSnapshot())
  const oldRequest = store.loadContext()
  const sameSessionRequest = store.loadContext()
  assert.equal(requests.length, 1)
  store.setToken('member')
  const currentRequest = store.loadContext()
  assert.equal(requests.length, 2)
  const member = { navigation_revision: 'v1', subject: { user_id: 7, is_authenticated: true, is_superuser: false }, flat_items: {} }
  requests[0]({ subject: { is_authenticated: true, is_superuser: true }, flat_items: {} })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(access().context, null)
  assert.equal(access().loading, true)
  requests[1](member)
  await Promise.all([oldRequest, sameSessionRequest, currentRequest])
  assert.deepEqual(access().context, member)
  assert.equal(access().isReady, true)

  store.dispose()
  store = createFeatureAccessSession('member')
  await store.loadContext()
  assert.equal(access().isVerified, false)
  const failedCheck = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  revisions[0].reject(new Error('network unavailable'))
  await assert.rejects(failedCheck, /network unavailable/)
  assert.equal(access().isVerified, false)
  const secondCheck = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  revisions[1].resolve({ revision: 'v1', user_id: 7 })
  await secondCheck
  assert.equal(access().isVerified, true)
  assert.equal(requests.length, 2, 'unchanged account and revision reuses the cached context')

  const changed = store.revalidateContext()
  revisions[2].resolve({ revision: 'v2', user_id: 7 })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(access().isVerified, false, 'known stale permission cannot keep the page mounted')
  requests[2]({ ...member, navigation_revision: 'v2', subject: { ...member.subject, user_id: 7 } })
  await changed
  assert.equal(access().isVerified, true)

  const cacheKey = [...entries.keys()][0]
  const memberCache = entries.get(cacheKey)
  store.setToken(null)
  assert.equal(access().isReady, false)
  assert.equal(access().isVerified, false)
  const anonymousRequest = store.loadContext()
  requests[3]({ subject: { is_authenticated: false, is_superuser: false }, flat_items: {} })
  await anonymousRequest
  assert.equal(access().context.subject.is_authenticated, false)

  store.setToken('member')
  entries.set(cacheKey, memberCache)
  await store.loadContext()
  const initialRevisionCount = revisions.length
  const verification = store.ensureVerified()
  const sharedVerification = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(revisions.length, initialRevisionCount + 1)
  revisions.at(-1).reject(Object.assign(new Error('timeout'), { code: 'ECONNABORTED' }))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(revisions.length, initialRevisionCount + 2)
  assert.equal(access().isVerified, false)
  assert.equal(access().isVerificationPending, true)
  revisions.at(-1).resolve({ revision: 'v2', user_id: 7 })
  await Promise.all([verification, sharedVerification])
  assert.equal(access().isVerified, true)
  assert.equal(access().isVerificationPending, false)

  store.dispose()
  store = createFeatureAccessSession('member')
  await store.loadContext()
  const unavailable = store.ensureVerified()
  const networkError = Object.assign(new Error('gateway unavailable'), { response: { status: 502 } })
  await new Promise(resolve => setImmediate(resolve))
  revisions.at(-1).reject(networkError)
  await new Promise(resolve => setImmediate(resolve))
  revisions.at(-1).reject(networkError)
  await assert.rejects(unavailable, /gateway unavailable/)
  assert.equal(revisions.length, initialRevisionCount + 4)
  assert.equal(access().isVerified, false)
  assert.equal(access().isVerificationPending, false)
  assert.ok(access().error)

  const denied = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  revisions.at(-1).reject(Object.assign(new Error('forbidden'), { response: { status: 403 } }))
  await assert.rejects(denied, /forbidden/)
  assert.equal(revisions.length, initialRevisionCount + 5)
  assert.equal(access().context, null)
  assert.equal(access().isVerificationPending, false)

  // A connected permission socket calls revalidateContext after the host comes back.
  // A denied session stays denied, while a cold start that hit only 502s can recover.
  const requestsAfterDenial = requests.length
  await store.revalidateContext()
  assert.equal(requests.length, requestsAfterDenial)
  store.dispose()
  store = createFeatureAccessSession('cold-start')
  const coldStart = store.ensureVerified()
  for (let attempt = 0; attempt < 2; attempt++) {
    await new Promise(resolve => setImmediate(resolve))
    requests.at(-1)(Promise.reject(networkError))
  }
  await assert.rejects(coldStart, /gateway unavailable/)
  assert.equal(access().isVerified, false)
  const afterOutage = requests.length
  const recovery = store.revalidateContext()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(requests.length, afterOutage + 1, 'fetch a fresh context when the first load never completed')
  requests.at(-1)(member)
  await recovery
  assert.equal(access().isVerified, true)

  store.dispose()
  const session = createFeatureAccessSession('original')
  const snapshots = []
  const unsubscribe = session.subscribe(() => snapshots.push(session.getSnapshot()))
  assert.equal(session.getSnapshot(), session.getSnapshot(), 'reads share a stable snapshot')
  const beforeSwitch = session.loadContext()
  const finishOldRequest = requests.at(-1)
  session.setToken('other')
  session.setToken('original')
  await Promise.resolve()
  assert.equal(session.getSnapshot().loading, false)
  const afterSwitch = session.loadContext()
  const memberSnapshot = { ...member, navigation_revision: 'new' }
  finishOldRequest({ ...member, subject: { ...member.subject, is_superuser: true } })
  assert.equal(await beforeSwitch, null)
  assert.equal(session.getSnapshot().context, null)
  requests.at(-1)(memberSnapshot)
  await afterSwitch
  assert.equal(session.getSnapshot().context, memberSnapshot)
  assert.equal(snapshots.some(snapshot => snapshot.context?.subject.is_superuser), false)
  unsubscribe()
  const emitted = snapshots.length
  session.dispose()
  assert.equal(session.getSnapshot().context, null)
  assert.equal(snapshots.length, emitted)
})
