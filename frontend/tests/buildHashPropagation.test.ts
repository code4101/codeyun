import assert from 'node:assert/strict'
import path from 'node:path'
import os from 'node:os'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'
import vue from '@vitejs/plugin-vue'
import { stableSharedChunks } from '../tooling/stableSharedChunks.ts'

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

async function fixture(value: string, stable: boolean) {
  const root = path.join(os.tmpdir(), 'codeyun', 'virtual-build-fixture').replaceAll('\\', '/')
  const source = new Map([
    ['index.html', '<div id="app"></div><script type="module" src="./main.ts"></script>'],
    ['main.ts', 'import { createApp } from "vue"; import App from "./App.vue"; import "./style.css"; createApp(App).mount("#app"); window.pages=['
      + Array.from({ length: 6 }, (_, i) => `()=>import("./page${i}.vue")`).join(',') + ']'],
    ['App.vue', '<script setup>import {api} from "./api.ts"</script><template><div>{{api()}}</div></template>'],
    ['api.ts', 'export function api() { return "shared API" }'],
    ['style.css', '.shared{color:red}'],
    ...Array.from({ length: 6 }, (_, i): [string, string] => [`page${i}.vue`,
      '<script setup>import {api} from "./api.ts";import "./style.css"</script><template><div class="shared">'
      + (i === 0 ? value : `page ${i}`) + '{{api()}}</div></template>']),
  ].map(([name, code]) => [root + '/' + name, code]))
  const result = await build({ configFile: false, root, publicDir: false, logLevel: 'silent',
    resolve: { alias: { vue: path.join(frontend, 'node_modules/vue/dist/vue.runtime.esm-bundler.js') } },
    plugins: [{ name: 'virtual-fixture', enforce: 'pre', resolveId(id, importer) {
      const target = id.startsWith('.') && importer ? path.posix.normalize(path.posix.join(path.posix.dirname(importer), id)) : id
      return source.has(target) ? target : null
    }, load: id => source.get(id) ?? null }, vue()],
    build: { write: false, emptyOutDir: false, reportCompressedSize: false, minify: false,
      rollupOptions: { input: root + '/index.html', output: stable
        ? { manualChunks: stableSharedChunks(root + '/index.html'), onlyExplicitManualChunks: false, hoistTransitiveImports: false }
        : undefined } },
  })
  assert.ok(!Array.isArray(result) && 'output' in result)
  return new Map(result.output.filter(chunk => chunk.type === 'chunk').map(chunk => [chunk.name, chunk]))
}

test('Vite HTML, shared CSS and real SFC wrappers preserve unrelated page chunks', async () => {
  const before = await fixture('before', true), after = await fixture('after', true)
  for (let i = 1; i < 6; i++) assert.equal(before.get(`page${i}`)?.fileName, after.get(`page${i}`)?.fileName)
  assert.notEqual(before.get('page0')?.fileName, after.get('page0')?.fileName)
})
