import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { build } from 'esbuild'
import { compileScript, parse } from 'vue/compiler-sfc'
import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'

test('the standalone workbench pane preserves content, named slots and pane attributes', async () => {
  const file = new URL('../../../lingnet/lingnet/web/standalone/workbench/WorkbenchPane.vue', import.meta.url)
  const filename = fileURLToPath(file)
  const { descriptor, errors } = parse(await readFile(file, 'utf8'), { filename })
  assert.deepEqual(errors, [])
  const { content } = compileScript(descriptor, { id: filename, inlineTemplate: true })
  const compiled = await build({
    stdin: { contents: content, loader: 'ts' }, bundle: true, write: false, format: 'esm', platform: 'node',
    plugins: [{ name: 'standalone-vue', setup(builder) {
      builder.onResolve({ filter: /^vue$/ }, () => ({ path: import.meta.resolve('vue'), external: true }))
    } }],
  })
  const { default: Pane } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)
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
})
