import assert from 'node:assert/strict'
import test from 'node:test'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { JSDOM } from 'jsdom'
import { build } from 'esbuild'

test('slow or failed workspace views leave the workspace visible under a parent Suspense', async () => {
  const result = await build({
    entryPoints: [fileURLToPath(new URL('../src/standard/notes/center/asyncWorkspaceComponent.ts', import.meta.url))],
    bundle: true, write: false, format: 'cjs', platform: 'node', packages: 'external',
  })
  const dom = new JSDOM('<div id="workspace-test"></div>')
  const saved = new Map(['window', 'document', 'Element', 'HTMLElement', 'SVGElement']
    .map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]))
  for (const key of saved.keys()) globalThis[key] = key === 'window' ? dom.window : dom.window[key]
  let app
  try {
    const require = createRequire(new URL('../package.json', import.meta.url))
    const module = { exports: {} }
    new Function('require', 'module', 'exports', result.outputFiles[0].text)(require, module, module.exports)
    const { createApp, h, Suspense, nextTick, ref } = require('vue')
    const { asyncWorkspaceComponent } = module.exports
    let resolveView, rejectView
    const pending = new Promise(resolve => { resolveView = resolve })
    const broken = new Promise((_, reject) => { rejectView = reject })
    const SlowView = asyncWorkspaceComponent(() => pending, '日历视图')
    const BrokenView = asyncWorkspaceComponent(() => broken, '列表视图')
    const failed = ref(false)
    app = createApp({ render: () => h(Suspense, null, {
      default: () => h('main', [h('nav', '日记菜单'), h(failed.value ? BrokenView : SlowView)]),
      fallback: () => h('div', '全屏等待'),
    }) })
    app.config.errorHandler = () => {}
    app.mount('#workspace-test')
    const settle = async () => { await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
    assert.equal(document.querySelector('nav')?.textContent, '日记菜单')
    assert.equal(document.querySelector('[role="status"]')?.textContent, '正在加载日历视图…')
    assert.ok(!document.body.textContent.includes('全屏等待'))
    resolveView({ render: () => h('article', '日历已就绪') })
    await settle()
    assert.equal(document.querySelector('article')?.textContent, '日历已就绪')
    failed.value = true
    await nextTick()
    rejectView(new Error('connection interrupted'))
    await settle()
    assert.equal(document.querySelector('nav')?.textContent, '日记菜单')
    assert.match(document.querySelector('[role="alert"]')?.textContent, /列表视图加载失败/)
    assert.equal(document.querySelector('button')?.textContent, '重新加载')
  } finally {
    app?.unmount()
    dom.window.close()
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  }
})
