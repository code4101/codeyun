import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import vue from '@vitejs/plugin-vue'
import { createServer } from 'vite'
import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'

test('Vite preserves workbench content, named slots and pane attributes', async () => {
  const server = await createServer({
    root: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
    configFile: false, plugins: [vue()], optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, watch: null, hmr: false },
  })
  try {
    const { default: Pane } = await server.ssrLoadModule('/src/components/layout/WorkbenchPane.vue')
    const html = await renderToString(createSSRApp({
      render: () => h(Pane, { scroll: 'hidden', class: 'runtime-pane' }, {
        header: () => h('h2', '运行管理'),
        default: () => h('p', '设备温度'),
        footer: () => h('small', '实时刷新'),
      }),
    }))
    for (const text of ['运行管理', '设备温度', '实时刷新', 'runtime-pane', 'overflow:hidden']) {
      assert.ok(html.includes(text), `missing rendered pane content: ${text}`)
    }
  } finally {
    await server.close()
  }
})
