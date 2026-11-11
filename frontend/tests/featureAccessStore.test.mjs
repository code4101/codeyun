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
        contents: 'export const fetchAccessContext = async () => null; export const useUserStore = () => ({ token: null })',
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
      export { requests } from '@/api/access'; export { user } from '@/store/userStore'`, resolveDir: root },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
    plugins: [{ name: 'session-stubs', setup(builder) {
      builder.onResolve({ filter: /^@\// }, args => ({ path: args.path, namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, args => ({ resolveDir: root, contents:
        args.path === '@/api/access'
          ? 'export const requests = []; export const fetchAccessContext = () => new Promise(resolve => requests.push(resolve))'
          : 'import { reactive } from "vue"; export const user = reactive({ token: "admin" }); export const useUserStore = () => user',
      }))
    } }],
  })
  const require = createRequire(path.join(root, 'package.json'))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(require, module, module.exports)
  const { useFeatureAccessStore, requests, user } = module.exports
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
  user.token = null
  assert.equal(store.isReady, false)
  const anonymousRequest = store.ensureLoaded()
  requests[2]({ subject: { is_authenticated: false, is_superuser: false }, flat_items: {} })
  await anonymousRequest
  assert.equal(store.context.subject.is_authenticated, false)
})
