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
