import assert from 'node:assert/strict'
import { readFile, stat } from 'node:fs/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import path from 'node:path'
import test from 'node:test'

// Run after `npm run build`: verify the emitted graph, including dependencies
// pulled into shared chunks by build plugins, rather than source import syntax.
const dist = process.env.CODEYUN_FRONTEND_DIST
  ? pathToFileURL(path.resolve(process.env.CODEYUN_FRONTEND_DIST) + path.sep)
  : new URL('../dist/', import.meta.url)
const manifest = JSON.parse(await readFile(new URL('.vite/manifest.json', dist), 'utf8'))
const mainApp = 'src/startMainApp.ts'
const feedbackMount = 'src/standard/attendance/feedback/mount.tsx'

test('lazy/shared chunks do not import the application boot entry for code or CSS', () => {
  const backwards = Object.entries(manifest).filter(([key, chunk]) => key !== 'index.html'
    && chunk.imports?.some(dependency => dependency === 'index.html' || dependency === mainApp))
  assert.deepEqual(backwards.map(([key]) => key), [], 'boot entry imports invalidate unrelated pages')
})

function staticFiles(entries) {
  const visited = new Set()
  const files = new Set()
  function visit(key) {
    if (visited.has(key)) return
    visited.add(key)
    const chunk = manifest[key]
    assert.ok(chunk, `Missing manifest entry: ${key}`)
    files.add(chunk.file)
    for (const css of chunk.css ?? []) files.add(css)
    for (const dependency of chunk.imports ?? []) visit(dependency)
  }
  entries.forEach(visit)
  return files
}

const mainLayout = 'src/layout/MainLayout.vue'
const home = 'src/standard/home/route.ts'
const auth = 'src/standard/account/authRoutes.ts'
for (const page of [home, auth]) {
  test(`${page} keeps feature bundles outside its startup graph`, async () => {
    const files = staticFiles(page === home ? ['index.html', mainApp, page, mainLayout] : ['index.html', mainApp, page])
    const independentRoutes = page === auth ? [mainLayout, home] : [auth]
    for (const feature of [
      ...independentRoutes,
      'src/standard/account/forbidden/route.ts',
      'src/plugins/modules/project-graph/page.vue',
      'src/standard/library/workspace/page.vue',
      'src/standard/notes/components/NoteSheetWorkspace.vue',
      'src/standard/tools/software-downloads/route.ts',
      'src/standard/admin/url-compatibility/route.ts',
      feedbackMount,
    ]) {
      assert.ok(manifest[feature], `Missing lazy feature: ${feature}`)
      assert.ok(!files.has(manifest[feature].file), `Startup imports ${feature}`)
    }
    for (const file of files) {
      assert.doesNotMatch(file, /file-viewer|RTFJS|pdfjs|handsontable|editor-core|echarts|maplibre|elk-vendor/)
    }
    const bytes = (await Promise.all([...files].map(file => stat(fileURLToPath(new URL(file, dist))))))
      .reduce((sum, file) => sum + file.size, 0)
    assert.ok(bytes < 1_000_000, `Startup assets exceed 1 MB: ${bytes} bytes`)
  })
}

test('direct feedback entry loads React without the Vue application or its shared chunks', () => {
  const files = staticFiles(['index.html', feedbackMount])
  assert.ok(!files.has(manifest[mainApp].file))
  assert.ok([...files].some(file => /react-runtime/.test(file)))
  for (const file of files) assert.doesNotMatch(file, /app-shared|page-registry|reactPage|MainLayout|(?:^|[/_-])vue(?:[-_.]|$)/i)
})
