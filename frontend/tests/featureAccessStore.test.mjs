import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

test('superusers honor effective feature decisions instead of bypassing them', async () => {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
  const compiled = await build({
    stdin: { contents: `export * from './src/store/featureAccessStore';
      export { createFeatureAccessSession } from './src/features/access/featureAccessSession'`, resolveDir: root },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
    plugins: [{ name: 'api-stubs', setup(builder) {
      builder.onResolve({ filter: /^@\// }, args => ({ path: args.path, namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: 'export const fetchAccessContext = async () => ({ subject: { is_superuser: true }, flat_items: { home: { effective_value: true }, legacy: { effective_value: false } } }); export const fetchAccessContextRevision = async () => null; export const useUserStore = () => ({ token: null })',
      }))
    } }],
  })
  const require = createRequire(path.join(root, 'package.json'))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(require, module, module.exports)
  const { createFeatureAccessSession, featureAccessSessionKey, useFeatureAccessStore } = module.exports
  const session = createFeatureAccessSession(null)
  const pinia = require('pinia').createPinia()
  const app = require('vue').createSSRApp({})
  app.provide(featureAccessSessionKey, session)
  app.use(pinia)
  const store = useFeatureAccessStore(pinia)
  await session.ensureVerified()
  assert.equal(store.isVerified, true)
  assert.equal(store.isAllowed('home'), true)
  assert.equal(store.isAllowed('legacy'), false)
  assert.equal(store.isAllowed('unknown'), false)
  store.$dispose()
  assert.equal(session.getSnapshot().verified, true)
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
    stdin: { contents: `export * from './src/store/featureAccessStore';
      export { createFeatureAccessSession } from './src/features/access/featureAccessSession';
      export { requests, revisions } from '@/api/access'; export { user } from '@/store/userStore'`, resolveDir: root },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
    plugins: [{ name: 'session-stubs', setup(builder) {
      builder.onResolve({ filter: /^@\// }, args => ({ path: args.path, namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, args => ({ resolveDir: root, contents:
        args.path === '@/api/access'
          ? `export const requests = [], revisions = [];
            export const fetchAccessContext = () => new Promise(resolve => requests.push(resolve));
            export const fetchAccessContextRevision = () => new Promise((resolve, reject) => revisions.push({ resolve, reject }));`
          : 'import { reactive } from "vue"; export const user = reactive({ token: "admin" }); export const useUserStore = () => user',
      }))
    } }],
  })
  const require = createRequire(path.join(root, 'package.json'))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(require, module, module.exports)
  const { createFeatureAccessSession, useFeatureAccessStore, requests, revisions, user } = module.exports
  const pinia = require('pinia').createPinia()
  require('pinia').setActivePinia(pinia)
  let store = useFeatureAccessStore(pinia)
  const oldRequest = store.loadContext()
  const sameSessionRequest = store.loadContext()
  assert.equal(requests.length, 1)
  user.token = 'member'
  const currentRequest = store.loadContext()
  assert.equal(requests.length, 2)
  const member = { navigation_revision: 'v1', subject: { user_id: 7, is_authenticated: true, is_superuser: false }, flat_items: {} }
  requests[0]({ subject: { is_authenticated: true, is_superuser: true }, flat_items: {} })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(store.context, null)
  assert.equal(store.loading, true)
  requests[1](member)
  await Promise.all([oldRequest, sameSessionRequest, currentRequest])
  assert.deepEqual(store.context, member)
  assert.equal(store.isReady, true)

  store.$dispose()
  store = useFeatureAccessStore(pinia)
  await store.ensureLoaded()
  assert.equal(store.isVerified, false)
  const failedCheck = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  revisions[0].reject(new Error('network unavailable'))
  await assert.rejects(failedCheck, /network unavailable/)
  assert.equal(store.isVerified, false)
  const secondCheck = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  revisions[1].resolve({ revision: 'v1', user_id: 7 })
  await secondCheck
  assert.equal(store.isVerified, true)
  assert.equal(requests.length, 2, 'unchanged account and revision reuses the cached context')

  const changed = store.revalidateContext()
  revisions[2].resolve({ revision: 'v2', user_id: 7 })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(store.isVerified, false, 'known stale permission cannot keep the page mounted')
  requests[2]({ ...member, navigation_revision: 'v2', subject: { ...member.subject, user_id: 7 } })
  await changed
  assert.equal(store.isVerified, true)

  const cacheKey = [...entries.keys()][0]
  const memberCache = entries.get(cacheKey)
  user.token = null
  assert.equal(store.isReady, false)
  assert.equal(store.isVerified, false)
  const anonymousRequest = store.ensureLoaded()
  requests[3]({ subject: { is_authenticated: false, is_superuser: false }, flat_items: {} })
  await anonymousRequest
  assert.equal(store.context.subject.is_authenticated, false)

  user.token = 'member'
  entries.set(cacheKey, memberCache)
  await store.ensureLoaded()
  const initialRevisionCount = revisions.length
  const verification = store.ensureVerified()
  const sharedVerification = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(revisions.length, initialRevisionCount + 1)
  revisions.at(-1).reject(Object.assign(new Error('timeout'), { code: 'ECONNABORTED' }))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(revisions.length, initialRevisionCount + 2)
  assert.equal(store.isVerified, false)
  assert.equal(store.isVerificationPending, true)
  revisions.at(-1).resolve({ revision: 'v2', user_id: 7 })
  await Promise.all([verification, sharedVerification])
  assert.equal(store.isVerified, true)
  assert.equal(store.isVerificationPending, false)

  store.$dispose()
  store = useFeatureAccessStore(pinia)
  await store.ensureLoaded()
  const unavailable = store.ensureVerified()
  const networkError = Object.assign(new Error('gateway unavailable'), { response: { status: 502 } })
  await new Promise(resolve => setImmediate(resolve))
  revisions.at(-1).reject(networkError)
  await new Promise(resolve => setImmediate(resolve))
  revisions.at(-1).reject(networkError)
  await assert.rejects(unavailable, /gateway unavailable/)
  assert.equal(revisions.length, initialRevisionCount + 4)
  assert.equal(store.isVerified, false)
  assert.equal(store.isVerificationPending, false)
  assert.ok(store.error)

  const denied = store.ensureVerified()
  await new Promise(resolve => setImmediate(resolve))
  revisions.at(-1).reject(Object.assign(new Error('forbidden'), { response: { status: 403 } }))
  await assert.rejects(denied, /forbidden/)
  assert.equal(revisions.length, initialRevisionCount + 5)
  assert.equal(store.context, null)
  assert.equal(store.isVerificationPending, false)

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
