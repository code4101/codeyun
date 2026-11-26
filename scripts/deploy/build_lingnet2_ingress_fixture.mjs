import { existsSync } from 'node:fs'
import { resolve, sep } from 'node:path'
import { pathToFileURL } from 'node:url'

// Match LingNet2's verify-host-release.ts modes with isolated output and no .env files.
const [source, mode] = process.argv.slice(2)
if (!source || !['production', 'lingnet2-release'].includes(mode)) {
  throw new Error('Expected a source frontend and a CodeYun build mode')
}
const frontend = resolve(source)
const scratch = resolve(process.cwd())
if (frontend === scratch || scratch.startsWith(frontend + sep)) {
  throw new Error('Build scratch must be outside the source frontend')
}
// The host config starts a nested production build of the offline reader.
for (const name of ['.env', '.env.local', '.env.production', '.env.production.local']) {
  if (existsSync(resolve(frontend, 'offline-library', name))) {
    throw new Error('Use a frontend source tree without offline-library .env files')
  }
}

const outDir = resolve(scratch, mode)
if (existsSync(outDir)) throw new Error(`Expected a fresh build directory at ${outDir}`)
const { build } = await import(pathToFileURL(resolve(frontend, 'node_modules/vite/dist/node/index.js')))
// The bundled loader normally supplies __dirname to CodeYun's Vite config.
globalThis.__dirname = frontend
console.log(`Building CodeYun ${mode}`)
await build({
  root: frontend,
  // The default config loader writes a bundled config into source node_modules.
  configLoader: 'runner',
  envDir: false,
  cacheDir: resolve(scratch, 'vite-cache'),
  mode,
  logLevel: 'error',
  build: { outDir, emptyOutDir: false },
})
