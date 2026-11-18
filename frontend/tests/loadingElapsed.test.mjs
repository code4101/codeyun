import assert from 'node:assert/strict'
import test from 'node:test'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { JSDOM } from 'jsdom'
import { build } from 'esbuild'
import { compileScript, parse } from '@vue/compiler-sfc'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
test('loading wait continues from its origin, resets for later routes and releases its timer', async () => {
  const filename = path.join(root, 'src/components/AppLoadingElapsed.vue')
  const { descriptor } = parse(await readFile(filename, 'utf8'), { filename })
  const compiled = compileScript(descriptor, { id: 'loading-elapsed', inlineTemplate: true }).content
  const result = await build({ stdin: { contents: compiled, loader: 'ts', resolveDir: root }, bundle: true, write: false, format: 'cjs', platform: 'node', packages: 'external' })
  const dom = new JSDOM('<div id="test-clock"></div>')
  const saved = new Map(['window', 'document', 'Element', 'HTMLElement', 'SVGElement', 'performance', 'setInterval', 'clearInterval']
    .map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]))
  let now = 5000
  const timers = new Map()
  Object.assign(globalThis, { window: dom.window, document: dom.window.document,
    Element: dom.window.Element, HTMLElement: dom.window.HTMLElement, SVGElement: dom.window.SVGElement })
  Object.defineProperty(globalThis, 'performance', { configurable: true, value: { now: () => now } })
  globalThis.setInterval = callback => { timers.set(1, callback); return 1 }
  globalThis.clearInterval = id => timers.delete(id)
  let app
  try {
    const module = { exports: {} }
    const require = createRequire(path.join(root, 'package.json'))
    new Function('require', 'module', 'exports', result.outputFiles[0].text)(require, module, module.exports)
    const { createApp, h, nextTick, ref } = require('vue')
    const origin = ref(0)
    app = createApp({ render: () => h(module.exports.default, { startedAt: origin.value }) })
    app.mount('#test-clock')
    assert.equal(document.querySelector('p').textContent, '总等待 5.0 秒')
    now = 6500; timers.get(1)(); await nextTick()
    assert.equal(document.querySelector('p').textContent, '总等待 6.5 秒')
    origin.value = 6400; await nextTick()
    assert.equal(document.querySelector('p').textContent, '总等待 0.1 秒')
    app.unmount(); app = null
    assert.equal(timers.size, 0)
  } finally {
    app?.unmount()
    dom.window.close()
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  }
})
