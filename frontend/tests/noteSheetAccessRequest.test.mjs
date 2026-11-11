import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

async function loadApi() {
  const compiled = await build({
    stdin: { contents: `export * from './src/api/noteSheets'; export { calls, setFailure } from '@/api'`, resolveDir: root },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
    plugins: [{ name: 'api-stubs', setup(builder) {
      builder.onResolve({ filter: /^@\// }, args => ({ path: args.path, namespace: 'stub' }))
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, args => {
        assert.equal(args.path, '@/api', 'resources should not depend on a profile preflight')
        return { contents: `
          export const calls = [];
          export let failure;
          export const setFailure = value => { failure = value; calls.length = 0 };
          const request = async (...args) => {
            calls.push(args);
            if (failure) throw failure;
            return { data: { access: { can_view: true, can_edit: false } } };
          };
          export default { get: request, put: request, patch: request, post: request };
        ` }
      })
    } }],
  })
  const require = createRequire(path.join(root, 'package.json'))
  const module = { exports: {} }
  new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(require, module, module.exports)
  return module.exports
}

test('resource access decisions return directly; 403 never triggers profile fetch or replay', async () => {
  const api = await loadApi()
  const operations = [
    () => api.fetchNoteSheet(1),
    () => api.fetchWorkbook(1),
    () => api.updateNoteSheet(1, {}),
    () => api.patchNoteSheetCells(1, {}),
    () => api.patchNoteSheet(1, {}),
  ]
  for (const operation of operations) {
    const denial = { isAxiosError: true, response: { status: 403 } }
    api.setFailure(denial)
    await assert.rejects(operation, error => error === denial)
    assert.equal(api.calls.length, 1)
  }
  api.setFailure({ isAxiosError: true, response: { status: 404 } })
  assert.equal(await api.fetchNoteSheet(1), null)
  assert.equal(await api.fetchWorkbook(1), null)
  api.setFailure(null)
  assert.deepEqual((await api.fetchNoteSheet(1)).access, { can_view: true, can_edit: false })
  assert.equal(api.calls.length, 1)
})
