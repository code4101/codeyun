import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

test('the compatibility inventory and native resolver share fixed targets, aliases and prefix rules', async () => {
  const result = await build({
    stdin: {
      contents: `export * from './urlCompatibility'; export * from './resolveCompatibility'; export * from './htmlCompatibility';`,
      resolveDir: fileURLToPath(new URL('../src/router/', import.meta.url)),
    },
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external', metafile: true,
  })
  const module = { exports: {} }
  new Function('require', 'module', 'exports', result.outputFiles[0].text)(createRequire(import.meta.url), module, module.exports)
  const { collectUrlCompatibility, collectHtmlCompatibility, followCompatibilityUrl } = module.exports
  const emittedImports = Object.values(result.metafile.outputs).flatMap(output => output.imports)
  assert.ok(!emittedImports.some(dependency => /^vue(?:-router)?$/.test(dependency.path)))
  const rules = collectUrlCompatibility()
  const byInput = new Map(rules.map(rule => [rule.from, rule]))
  assert.equal(byInput.size, rules.length)
  assert.equal(byInput.get('/cluster/images').kind, '路由别名')
  assert.equal(byInput.get('/cluster/images').to, '/cluster/files')
  assert.equal(byInput.get('/notes/calendar').to, '/notes/center?tab=calendar')
  assert.equal(byInput.get('/attendance/:pathMatch(.*)*').to, '/kq5034/:pathMatch(.*)*')
  assert.equal(byInput.get('/standalone/:pathMatch(.*)*').to, '/:pathMatch(.*)*?ui=1')
  for (const [input, expected, replace = false] of [
    ['/tools/length-scale?keep=1#unit', '/tools/units?keep=1#unit'],
    ['/notes/calendar?tab=old&keep&filter=a+b&filter=2#day', '/notes/center?tab=calendar&keep&filter=a+b&filter=2#day'],
    ['/cluster/hardware-temperature?ui=0#old', '/cluster/runtime?ui=0#hardware-temperature'],
    ['/attendance/orders?course=5034#order', '/kq5034/orders?course=5034#order'],
    ['/standalone/tools/length-scale?ui=0&keep#unit', '/tools/units?ui=0&keep#unit', true],
    ['/standalone/attendance-feedback?course=5034#form', '/kq5034/feedback?course=5034&ui=1#form', true],
  ]) {
    const target = followCompatibilityUrl(new URL(input, 'https://codeyun.invalid'))
    assert.equal(target.url.pathname + target.url.search + target.url.hash, expected)
    assert.equal(target.replace, replace)
  }
  const html = '<script>location.replace("/kq5034/feedback" + location.search + location.hash)</script>'
  assert.equal(collectHtmlCompatibility('/attendance-feedback/index.html', html)[0].to, '/kq5034/feedback')
  assert.deepEqual(collectHtmlCompatibility('/index.html', '<html></html>'), [])
})
