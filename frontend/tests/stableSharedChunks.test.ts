import assert from 'node:assert/strict'
import test from 'node:test'
import { rollup } from 'rollup'
import { stableSharedChunks } from '../tooling/stableSharedChunks.ts'

async function build(probe: string, stable: boolean, library = false) {
  const entry = '/app/main.js'
  const sources: Record<string, string> = {
    [entry]: 'import App from "/app/App.vue"; import {api} from "/app/api.js"; console.log(api(), App);'
      + Array.from({ length: 8 }, (_, i) => `import("/app/page${i}.js");`).join(''),
    '/app/api.js': 'import {value} from "/lib/token.js"; export function api() { return value }',
    '/lib/token.js': 'export const value = "stable API"',
    '/app/App.vue': 'import component from "/app/App.vue?script.ts"; component.render = () => "app"; export default component',
    '/app/App.vue?script.ts': 'export default { setup() { return {} } }',
  }
  for (let i = 0; i < 8; i++) sources[`/app/page${i}.js`] =
    `import {api} from "/app/api.js"; console.log(api(), ${JSON.stringify(i === 0 ? probe : `page ${i}`)});`
  if (library) {
    sources[entry] += 'import {button} from "/app/node_modules/element-plus/es/components/button/index.mjs";'
      + 'import {select} from "/app/node_modules/element-plus/es/components/select/index.mjs"; console.log(button(), select());'
    sources['/app/node_modules/element-plus/es/components/button/index.mjs'] = 'import {vnode} from "/app/node_modules/vue/index.js"; export const button = () => vnode("button")'
    sources['/app/node_modules/vue/index.js'] = 'export const vnode = name => ({name})'
    sources['/app/node_modules/element-plus/es/components/select/index.mjs'] = 'import {option} from "/app/node_modules/element-plus/es/components/option/index.mjs"; export const value="select"; export const select=()=>option()'
    sources['/app/node_modules/element-plus/es/components/option/index.mjs'] = 'import {value} from "/app/node_modules/element-plus/es/components/select/index.mjs"; export const option=()=>value'
    sources[entry] += 'import {util} from "/app/node_modules/element-plus/es/utils/index.mjs"; console.log(util());'
    sources['/app/node_modules/element-plus/es/utils/index.mjs'] = 'import {hook} from "/lib/icon-helper.js"; export const util=()=>hook(); export const value="ready"'
    sources['/lib/icon-helper.js'] = 'export {hook} from "/app/node_modules/element-plus/es/hooks/index.mjs"'
    sources['/app/node_modules/element-plus/es/hooks/index.mjs'] = 'import {value} from "/app/node_modules/element-plus/es/utils/index.mjs"; export const hook=()=>value'
  }
  const bundle = await rollup({ input: entry, plugins: [{ name: 'fixture',
    resolveId: id => id in sources ? id : null, load: id => sources[id] ?? null }] })
  try {
    const result = await bundle.generate({ format: 'es', entryFileNames: '[name]-[hash].js',
      onlyExplicitManualChunks: false, manualChunks: stable ? stableSharedChunks(entry) : undefined })
    return new Map(result.output.filter(chunk => chunk.type === 'chunk').map(chunk => [chunk.name, chunk]))
  } finally { await bundle.close() }
}

test('one page edit preserves unrelated chunks without pulling lazy pages into startup', async () => {
  const legacyA = await build('before', false), legacyB = await build('after', false)
  const stableA = await build('before', true), stableB = await build('after', true)
  const changed = (a: typeof stableA, b: typeof stableA) => [...a].filter(([name, chunk]) => b.get(name)?.fileName !== chunk.fileName)
  assert.ok(changed(legacyA, legacyB).length >= 8, 'fixture reproduces the entry/lazy-page hash cycle')
  assert.equal(changed(stableA, stableB).length, 2, 'only main and the edited lazy page change')
  assert.equal(stableA.get('app-shared')?.fileName, stableB.get('app-shared')?.fileName)
  assert.ok(stableA.get('main')?.imports.includes(stableA.get('app-shared')!.fileName))
  assert.ok(stableA.get('main')?.imports.every(name => !name.startsWith('page')))
  assert.equal(stableA.get('app-shared')?.dynamicImports.length, 0)
  assert.ok('/lib/token.js' in stableA.get('app-shared')!.modules, 'pure dependencies stay with the shared chunk')
})

test('UI components have stable independent chunks and library cycles stay together', async () => {
  const before = await build('before', true, true), after = await build('after', true, true)
  assert.equal(before.get('el-button')?.fileName, after.get('el-button')?.fileName)
  assert.ok(before.has('el-option'))
  assert.ok(!before.has('el-select'), 'select/option cycle is one chunk')
  assert.ok(before.has('el-hooks'))
  assert.ok(!before.has('el-utils'), 'cycles through unassigned helpers stay in one chunk')
  assert.deepEqual(before.get('app-shared')?.imports, [])
})

test('shared external helpers cannot be absorbed into a dependent UI chunk', async () => {
  const entry = '/app/main.js'
  const utils = '/app/node_modules/element-plus/es/utils/index.mjs'
  const hooks = '/app/node_modules/element-plus/es/hooks/index.mjs'
  const helper = '/app/node_modules/@vueuse/core/index.mjs'
  const sources: Record<string, string> = {
    [entry]: `import {result} from ${JSON.stringify(hooks)}; console.log(result)`,
    [utils]: `import {flag} from ${JSON.stringify(helper)}; export const value = flag`,
    [hooks]: `import {value} from ${JSON.stringify(utils)}; import {flag} from ${JSON.stringify(helper)}; export const result = [value,flag]`,
    [helper]: 'export const flag = true',
  }
  const bundle = await rollup({ input: entry, plugins: [{name:'fixture', resolveId:id=>id in sources?id:null,load:id=>sources[id]??null}] })
  try {
    const {output} = await bundle.generate({format:'es', onlyExplicitManualChunks:false, manualChunks:stableSharedChunks(entry)})
    const chunks = output.filter(chunk=>chunk.type==='chunk')
    const byFile = new Map(chunks.map(chunk=>[chunk.fileName,chunk]))
    function visit(file: string, path: Set<string>) {
      assert.ok(!path.has(file), `Generated chunk initialization cycle: ${[...path,file].join(' -> ')}`)
      for (const dependency of byFile.get(file)?.imports??[]) visit(dependency,new Set([...path,file]))
    }
    chunks.forEach(chunk=>visit(chunk.fileName,new Set()))
  } finally { await bundle.close() }
})
