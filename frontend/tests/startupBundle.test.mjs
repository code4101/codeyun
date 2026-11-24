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
const mainApp = 'src/startReactNavigation.ts'
const legacyDriver = 'src/startMainApp.ts'
const feedbackMount = 'src/standard/attendance/feedback/mount.tsx'
const accountMount = 'src/standard/account/mount.tsx'
const forbiddenMount = 'src/standard/account/forbidden/mount.tsx'
const standaloneMounts = [feedbackMount, accountMount, forbiddenMount]

test('lazy/shared chunks do not import the application boot entry for code or CSS', () => {
  const backwards = Object.entries(manifest).filter(([key, chunk]) => key !== 'index.html'
    && chunk.imports?.some(dependency => dependency === 'index.html' || dependency === mainApp || dependency === legacyDriver))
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

const legacyApp = 'src/layout/mountLegacyApp.ts'
const home = 'src/standard/home/route.ts'
const auth = 'src/standard/account/authRoutes.ts'
const myAccount = 'src/standard/admin/my-account/route.tsx'
const notesTrash = 'src/standard/notes/trash/route.tsx'
const latexArchive = 'src/standard/author-contact/latexArchiveRoute.tsx'
const mobileSms = 'src/standard/messaging/mobile-sms/route.tsx'
const lights = 'src/standard/magic-craft/xor-matrix/route.tsx'
const zaohuaGrades = 'src/standard/zaohua/grades/route.tsx'
const notesPreparation = 'src/standard/notes/preparation/route.tsx'
const researchAuthors = 'src/standard/research/authors/route.tsx'
const githubProjects = 'src/standard/development/github-projects/route.tsx'
const digitalFootprint = 'src/standard/personal-data/digital-footprint/route.tsx'
const zaohuaFurnaces = 'src/standard/zaohua/furnaces/route.tsx'
const zaohuaHerbs = 'src/standard/zaohua/herbs/route.tsx'
const zaohuaAlchemy = 'src/standard/zaohua/alchemy/route.tsx'
const zaohuaPasture = 'src/standard/zaohua/pasture/route.tsx'
const volcanoAudio = 'src/standard/volcano-princess/audio/route.tsx'
const volcanoTheater = 'src/standard/volcano-princess/theater/route.tsx'
// Rollup can emit the shared 403 screen as an unnamed chunk when both the
// in-app view and the standalone entry use it. Follow the emitted graph.
const forbiddenFiles = [...staticFiles([forbiddenMount])]
  .filter(file => !/react-runtime|bundle-helpers/.test(file))
for (const page of [home, auth]) {
  test(`${page} keeps feature bundles outside its startup graph`, async () => {
    const files = staticFiles(['index.html', mainApp, page])
    const independentRoutes = page === auth ? [home] : [auth]
    for (const feature of [
      ...independentRoutes,
      legacyDriver,
      legacyApp,
      'src/plugins/modules/project-graph/page.vue',
      'src/standard/library/workspace/page.vue',
      'src/standard/notes/components/NoteSheetWorkspace.vue',
      'src/standard/tools/software-downloads/route.ts',
      'src/standard/tools/web-outline/route.ts',
      'src/standard/tools/units/route.ts',
      'src/standard/tools/password-generator/route.ts',
      'src/standard/admin/url-compatibility/route.ts',
      myAccount,
      notesTrash,
      latexArchive,
      mobileSms,
      lights,
      zaohuaGrades,
      notesPreparation,
      researchAuthors,
      githubProjects,
      digitalFootprint,
      zaohuaFurnaces,
      zaohuaHerbs,
      zaohuaAlchemy,
      zaohuaPasture,
      volcanoAudio,
      volcanoTheater,
      ...standaloneMounts,
    ]) {
      assert.ok(manifest[feature], `Missing lazy feature: ${feature}`)
      assert.ok(!files.has(manifest[feature].file), `Startup imports ${feature}`)
    }
    for (const file of forbiddenFiles) assert.ok(!files.has(file), `Startup imports 403 resource ${file}`)
    for (const file of files) {
      assert.doesNotMatch(file, /file-viewer|RTFJS|pdfjs|handsontable|editor-core|echarts|maplibre|elk-vendor/)
    }
    const bytes = (await Promise.all([...files].map(file => stat(fileURLToPath(new URL(file, dist))))))
      .reduce((sum, file) => sum + file.size, 0)
    assert.ok(bytes < 1_000_000, `Startup assets exceed 1 MB: ${bytes} bytes`)
  })
}

for (const mount of standaloneMounts) {
  test(`${mount} loads React without the Vue application or other standalone pages`, () => {
    const files = staticFiles(['index.html', mount])
    for (const entry of [mainApp, legacyDriver, legacyApp, auth, ...standaloneMounts.filter(entry => entry !== mount)]) {
      assert.ok(!files.has(manifest[entry].file), entry)
    }
    assert.ok([...files].some(file => /react-runtime/.test(file)))
    for (const file of files) assert.doesNotMatch(file, /app-shared|react-navigation-shared|page-catalog|reactPage|(?:^|[/_-])vue(?:[-_.]|$)/i)
  })
}

test('React pages load independently of the Vue route renderer', () => {
  assert.ok(!Object.keys(manifest).some(entry => /digital-footprint\/.*(?:auditData|page\.vue)/.test(entry)))
  for (const entry of [
    home,
    'src/standard/tools/software-downloads/route.ts',
    'src/standard/tools/web-outline/route.ts',
    'src/standard/tools/units/route.ts',
    'src/standard/tools/password-generator/route.ts',
    'src/standard/admin/url-compatibility/route.ts',
    myAccount,
    notesTrash,
    latexArchive,
    mobileSms,
    lights,
    zaohuaGrades,
    notesPreparation,
    researchAuthors,
    githubProjects,
    digitalFootprint,
    zaohuaFurnaces,
    zaohuaHerbs,
    zaohuaAlchemy,
    zaohuaPasture,
    volcanoAudio,
    volcanoTheater,
    auth,
    'src/standard/attendance/feedback/route.ts',
  ]) {
    for (const file of staticFiles([entry])) {
      assert.notEqual(file, manifest[legacyApp].file, entry)
      assert.doesNotMatch(file, /app-shared|vue-route-registry|reactPage|(?:^|[/_-])vue(?:[-_.]|$)/i, entry)
    }
  }
})

test('native navigation starts without the legacy driver, Vue runtime, or Pinia', async () => {
  const files = staticFiles(['index.html', mainApp])
  for (const file of files) {
    assert.doesNotMatch(file, /app-shared|startMainApp|mountLegacyApp|pinia|vue-route-registry|(?:^|[/_-])vue(?:[-_.]|$)/i)
    if (!file.endsWith('.js')) continue
    const code = await readFile(new URL(file, dist), 'utf8')
    assert.doesNotMatch(code, /__VUE_DEVTOOLS_GLOBAL_HOOK__|__VUE_INSTANCE_SETTERS__|__VUE_ROUTER_DEVTOOLS__/, file)
  }
})
