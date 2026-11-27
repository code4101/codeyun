import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'

test('failed navigation retries the target URL and bounds repeated reloads', async () => {
  const result = await build({
    entryPoints: [fileURLToPath(new URL('../src/router/routeResourceRecovery.ts', import.meta.url))],
    bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
  })
  const module = { exports: {} }
  new Function('require', 'module', 'exports', result.outputFiles[0].text)(createRequire(import.meta.url), module, module.exports)
  const { recoverRouteResource, finishRouteLoad } = module.exports
  const storage = new Map(), replacements = [], errors = [], committed = []
  const previousWindow = globalThis.window
  globalThis.window = {
    location: { href: 'http://localhost:5173/tools/open-score-study', replace: url => replacements.push(url) },
    sessionStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
  }
  try {
    const failure = new Error('Failed to fetch dynamically imported module')
    const target = '/tools/color-tools?mode=rgb#palette'
    const onError = message => errors.push(message)
    recoverRouteResource(failure, target, onError)
    const url = new URL(replacements[0])
    assert.equal(url.pathname, '/tools/color-tools')
    assert.equal(url.searchParams.get('mode'), 'rgb')
    assert.equal(url.hash, '#palette')
    assert.ok(url.searchParams.get('_route_retry'))
    recoverRouteResource(failure, target, onError)
    assert.equal(replacements.length, 1)
    assert.match(errors[0], /页面资源加载失败/)
    recoverRouteResource(new Error('business failure'), target, onError)
    assert.equal(errors[1], 'business failure')
    assert.equal(replacements.length, 1)
    window.location.href = replacements[0]
    finishRouteLoad(path => committed.push(path))
    assert.deepEqual(committed, [target])
    assert.equal(storage.size, 0)
  } finally {
    globalThis.window = previousWindow
  }
})
