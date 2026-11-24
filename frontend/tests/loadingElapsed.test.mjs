import assert from 'node:assert/strict'
import test from 'node:test'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { JSDOM } from 'jsdom'
import { build } from 'esbuild'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
test('loading wait continues from its origin, resets for later routes and releases its timer', async () => {
  const result = await build({
    entryPoints: [path.join(root, 'src/layout/AppGate.tsx')], alias: { '@': path.join(root, 'src') },
    loader: { '.css': 'empty', '.module.css': 'empty' },
    bundle: true, write: false, format: 'cjs', platform: 'node', packages: 'external',
  })
  const dom = new JSDOM('<div id="test-clock"></div>')
  const saved = new Map(['window', 'document', 'performance', 'IS_REACT_ACT_ENVIRONMENT']
    .map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]))
  let now = 5000
  const timers = new Map()
  Object.assign(globalThis, { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true })
  Object.defineProperty(globalThis, 'performance', { configurable: true, value: { now: () => now } })
  dom.window.setInterval = callback => { timers.set(1, callback); return 1 }
  dom.window.clearInterval = id => timers.delete(id)
  let app
  let act
  try {
    const module = { exports: {} }
    const require = createRequire(path.join(root, 'package.json'))
    new Function('require', 'module', 'exports', result.outputFiles[0].text)(require, module, module.exports)
    const { createElement } = require('react')
    act = require('react').act
    const { createRoot } = require('react-dom/client')
    app = createRoot(document.getElementById('test-clock'))
    const render = startedAt => act(() => app.render(createElement(module.exports.LoadingElapsed, { startedAt })))
    await render(0)
    assert.equal(document.querySelector('p').textContent, '总等待 5 秒')
    now = 6500; await act(() => timers.get(1)())
    assert.equal(document.querySelector('p').textContent, '总等待 6 秒')
    await render(6400)
    assert.equal(document.querySelector('p').textContent, '总等待 0 秒')
    await act(() => app.unmount()); app = null
    assert.equal(timers.size, 0)
  } finally {
    if (app) await act(() => app.unmount())
    dom.window.close()
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  }
})
