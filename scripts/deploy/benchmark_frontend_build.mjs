// Called only by the serialized Python benchmark provider. Probe changes exist
// in memory, never in source files or a published release.
import path from 'node:path'
import { build, loadConfigFromFile } from '../../frontend/node_modules/vite/dist/node/index.js'

const [profile, probe] = process.argv.slice(2)
process.env.NODE_ENV ??= 'production'
if (!['legacy', 'candidate'].includes(profile) || !['0', '1'].includes(probe)) throw Error('Invalid benchmark variant')
const loaded = await loadConfigFromFile({ command: 'build', mode: 'production' }, path.resolve('vite.config.ts'))
if (!loaded) throw Error('Missing Vite configuration')
const config = loaded.config
config.plugins.push({ name: 'entry-export-audit', writeBundle(_options, bundle) {
  const main = Object.values(bundle).find(chunk => chunk.type === 'chunk' && chunk.isEntry && chunk.name === 'main')
  if (main) {
    const owned = new Set(Object.keys(main.modules))
    const edges = Object.values(bundle).filter(chunk => chunk.type === 'chunk' && chunk !== main && chunk.imports.includes(main.fileName))
      .flatMap(chunk => Object.keys(chunk.modules).flatMap(id => (this.getModuleInfo(id)?.importedIds ?? [])
        .filter(dependency => owned.has(dependency)).map(dependency => [id, dependency])))
    console.log('MAIN_DEPENDENCY_EDGES ' + JSON.stringify(edges.slice(0, 30)))
  }
  for (const chunk of Object.values(bundle)) {
    if (chunk.type === 'chunk' && chunk.name === 'app-shared') {
      const owners = new Map(Object.values(bundle).filter(item => item.type === 'chunk')
        .flatMap(item => Object.keys(item.modules).map(id => [id, item.name])))
      console.log('SHARED_ENTRY_EDGES ' + JSON.stringify(Object.keys(chunk.modules).flatMap(id =>
        (this.getModuleInfo(id)?.importedIds ?? []).filter(dependency => owners.get(dependency) === 'main')
          .map(dependency => [id, dependency]))))
    }
    if (chunk.type === 'chunk' && chunk.name === 'app-shared') console.log('SHARED_MODULE_AUDIT ' + JSON.stringify(
      Object.entries(chunk.modules).sort((a, b) => b[1].renderedLength - a[1].renderedLength).slice(0, 20)
        .map(([id, info]) => [id, info.renderedLength])))
    if (chunk.type === 'chunk' && chunk.isEntry && chunk.name === 'main') {
      console.log('ENTRY_EXPORT_AUDIT ' + JSON.stringify(Object.entries(chunk.modules)
        .filter(([, info]) => info.renderedExports.length)
        .map(([id, info]) => [id.replaceAll('\\', '/'), info.renderedExports])))
    }
  }
} })
if (profile === 'legacy') { config.build.rollupOptions.output = undefined; config.build.reportCompressedSize = true }
if (probe === '1') config.plugins.push({
  name: 'single-page-benchmark-probe', enforce: 'pre',
  transform(code, id) {
    if (id.replaceAll('\\', '/') !== path.resolve('src/standard/home/page.vue').replaceAll('\\', '/')) return
    if (!code.includes('<template>')) throw Error('Benchmark page template changed')
    return code.replace('<template>', '<template><span hidden aria-hidden="true">codeyun-build-probe</span>')
  },
})
await build({ ...config, configFile: false })
