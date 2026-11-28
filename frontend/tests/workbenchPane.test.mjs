import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'
import { createElement as h } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

const compiled = await build({
  entryPoints: [fileURLToPath(new URL('../src/layout/AppFrame.tsx', import.meta.url))],
  bundle: true, write: false, platform: 'node', format: 'cjs', packages: 'external',
  loader: { '.css': 'empty' },
  plugins: [{
    name: 'app-frame-test-chrome',
    setup(builder) {
      builder.onResolve({ filter: /(?:AppSidebar|AuthorContactDialog)$/ }, args => ({
        path: args.path, namespace: 'app-chrome',
      }))
      builder.onLoad({ filter: /.*/, namespace: 'app-chrome' }, () => ({
        contents: 'export const AppSidebar = () => null; export const AuthorContactDialog = () => null',
      }))
    },
  }],
})
const bundled = { exports: {} }
new Function('require', 'module', 'exports', compiled.outputFiles[0].text)(createRequire(import.meta.url), bundled, bundled.exports)
const { AppFrame } = bundled.exports

test('the React route pane renders its page and delegates scrolling by route kind', () => {
  const View = ({ title }) => h('article', null, title)
  for (const workspace of [true, false]) {
    const markup = renderToStaticMarkup(h(AppFrame, {
      sidebar: {}, ui: 1, workspace, loading: null,
      reactPage: { View, key: 'doc:42', services: { title: '设备温度' } },
    }))
    const { window } = new JSDOM(markup)
    try {
      const pane = window.document.querySelector('main .workbench-pane .pane-body')
      assert.equal(pane.querySelector('article').textContent, '设备温度')
      assert.equal(pane.style.overflow, workspace ? 'hidden' : 'auto')
      assert.equal(pane.classList.contains('is-document'), !workspace)
    } finally {
      window.close()
    }
  }
})

test('the React route pane keeps current content during navigation and announces loading', () => {
  const markup = renderToStaticMarkup(h(AppFrame, {
    sidebar: {}, ui: 1, workspace: false, loading: 'navigation',
    reactPage: { View: () => h('p', null, '当前页面'), key: 'current', services: {} },
  }))
  const { window } = new JSDOM(markup)
  try {
    const pane = window.document.querySelector('.workbench-pane')
    assert.equal(pane.querySelector('p').textContent, '当前页面')
    const status = pane.querySelector('[role="status"]')
    assert.equal(status.getAttribute('aria-live'), 'polite')
    assert.equal(status.textContent, '正在加载页面…')
  } finally {
    window.close()
  }
})
