import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

test('superusers honor effective feature decisions instead of bypassing them', async () => {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
  const compiled = await build({
    entryPoints: [path.join(root, 'src/store/featureAccessStore.ts')],
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
    plugins: [{ name: 'api-stubs', setup(builder) {
      builder.onResolve({ filter: /^@\// }, args => ({ path: args.path, namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: 'export const fetchAccessContext = async () => null; export const fetchAccessContextRevision = async () => null; export const useUserStore = () => ({ token: null })',
      }))
    } }],
  })
  const require = createRequire(path.join(root, 'package.json'))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(require, module, module.exports)
  const store = module.exports.useFeatureAccessStore(require('pinia').createPinia())
  store.context = { subject: { is_superuser: true }, flat_items: {
    home: { effective_value: true }, legacy: { effective_value: false },
  } }
  assert.equal(store.isAllowed('home'), true)
  assert.equal(store.isAllowed('legacy'), false)
  assert.equal(store.isAllowed('unknown'), false)
})

test('account switches isolate pending contexts and cached roles', async () => {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
  const compiled = await build({
    stdin: { contents: `export * from './src/store/featureAccessStore';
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
  const { useFeatureAccessStore, requests, revisions, user } = module.exports
  const pinia = require('pinia').createPinia()
  require('pinia').setActivePinia(pinia)
  const store = useFeatureAccessStore(pinia)
  const oldRequest = store.loadContext()
  const sameSessionRequest = store.loadContext()
  assert.equal(requests.length, 1)
  user.token = 'member'
  const currentRequest = store.loadContext()
  assert.equal(requests.length, 2)
  const member = { subject: { is_authenticated: true, is_superuser: false }, flat_items: {} }
  requests[0]({ subject: { is_authenticated: true, is_superuser: true }, flat_items: {} })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(store.context, null)
  assert.equal(store.loading, true)
  requests[1](member)
  await Promise.all([oldRequest, sameSessionRequest, currentRequest])
  assert.deepEqual(store.context, member)
  assert.equal(store.isReady, true)

  store.applyContext({ ...member, navigation_revision: 'v1', subject: { ...member.subject, user_id: 7 } }, user.token, false)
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

  user.token = null
  assert.equal(store.isReady, false)
  assert.equal(store.isVerified, false)
  const anonymousRequest = store.ensureLoaded()
  requests[3]({ subject: { is_authenticated: false, is_superuser: false }, flat_items: {} })
  await anonymousRequest
  assert.equal(store.context.subject.is_authenticated, false)

  user.token = 'member'
  const cached = { ...member, navigation_revision: 'v3', subject: { ...member.subject, user_id: 7 } }
  store.applyContext(cached, user.token, false)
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
  revisions.at(-1).resolve({ revision: 'v3', user_id: 7 })
  await Promise.all([verification, sharedVerification])
  assert.equal(store.isVerified, true)
  assert.equal(store.isVerificationPending, false)

  store.applyContext(cached, user.token, false)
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
})
