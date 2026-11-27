import type { GetManualChunk } from 'rollup'
import { createHash } from 'node:crypto'

/** Keep shared code and styles out of the entry that names every lazy page.
 * Otherwise Rollup can export Vue/API helpers from main, making a page import
 * main while main imports that page. One leaf edit then invalidates the cycle.
 *
 * Core primitives, UI components and complete SFC pairs have separate chunks.
 * Shared CSS also needs its own chunk: otherwise Vite adds imports of main.js
 * to consumers of that CSS, even when main exports nothing.
 */
export function stableSharedChunks(entry: string, mainApp?: string, nativeApp?: string): GetManualChunk {
  let shared: Set<string> | undefined
  let assignments: Map<string, string> | undefined
  const root = entry.replaceAll('\\', '/').replace(/\/[^/]+$/, '/')
  const logicalKey = (id: string) => {
    const sharedRoot = id.indexOf('/lingnet/lingnet/web/')
    return id.startsWith(root) ? id.slice(root.length) : sharedRoot >= 0 ? id.slice(sharedRoot) : id
  }
  const named = (prefix: string, id: string) => prefix + createHash('sha256').update(logicalKey(id)).digest('hex').slice(0, 10)
  return (id, { getModuleInfo, getModuleIds }) => {
    if (!id.includes('?') && /\.(?:css|scss|sass|less)$/.test(id)) {
      return named('style-', id)
    }
    if (!shared) {
      function staticGraph(...entries: (string | undefined)[]) {
        const visited = new Set<string>()
        const pending = entries.flatMap(file => file ? [file.replaceAll('\\', '/')] : [])
        while (pending.length) {
          const current = pending.pop()!
          if (visited.has(current)) continue
          visited.add(current)
          for (const dependency of getModuleInfo(current)?.importedIds ?? []) pending.push(dependency)
        }
        return visited
      }
      const startup = staticGraph(entry, mainApp, nativeApp)
      const nativeStartup = staticGraph(nativeApp)
      const importers = new Map<string, string[]>()
      const volatile = new Set<string>()
      for (const current of getModuleIds()) {
        if (!startup.has(current)) continue
        const info = getModuleInfo(current)
        // SFC script/wrapper pairs mutate the same component object. Splitting
        // them can introduce a side-effect import of main into the shared chunk.
        if (info?.dynamicallyImportedIds.length || current.includes('.vue')) volatile.add(current)
        for (const dependency of info?.importedIds ?? []) {
          const parents = importers.get(dependency) ?? []
          parents.push(current)
          importers.set(dependency, parents)
        }
      }
      const queue = [...volatile]
      while (queue.length) {
        for (const parent of importers.get(queue.pop()!) ?? []) {
          if (!volatile.has(parent)) { volatile.add(parent); queue.push(parent) }
        }
      }
      shared = new Set([...startup].filter(module => {
        const info = getModuleInfo(module)
        if (volatile.has(module) || !info?.isIncluded || info.isEntry || info.dynamicImporters.length) return false
        const core = /\/node_modules\/(?:vue\/|@vue\/(?:runtime-core|runtime-dom|reactivity|shared)\/|vue-demi\/|axios\/)/.test(module)
        const helper = module.startsWith('\0') && /(?:vite\/preload-helper|commonjsHelpers|plugin-vue:export-helper)/.test(module)
        const source = (module.startsWith(root) || module.includes('/lingnet/lingnet/web/'))
          && !module.includes('/node_modules/') && /\.(?:tsx?|js|json)$/.test(module)
        return core || helper || source
      }))
      // Explicit chunks must also own their pure dependencies. Leaving one of
      // those in main creates a backwards import (and invalidates every user).
      const dependencies = [...shared]
      while (dependencies.length) {
        for (const dependency of getModuleInfo(dependencies.pop()!)?.importedIds ?? []) {
          const info = getModuleInfo(dependency)
          if (!shared.has(dependency) && !volatile.has(dependency) && info?.isIncluded && !info.isEntry) {
            shared.add(dependency)
            dependencies.push(dependency)
          }
        }
      }
      assignments = new Map([...shared].map(module => [module, nativeStartup.has(module) ? 'react-navigation-shared' : 'app-shared']))
      for (const module of getModuleIds()) {
        // Standalone React entries use these helpers without the Vue app.
        if (module.includes('vite/preload-helper') || module.includes('commonjsHelpers.js')) {
          assignments.set(module, 'bundle-helpers')
          continue
        }
        if (/\/node_modules\/(?:react|react-dom|scheduler)\//.test(module)) {
          assignments.set(module, 'react-runtime')
          continue
        }
        // The former Vue entry no longer gives the runtime a static owner.
        // Keep it out of Element Plus chunks, which import both runtime and icons.
        if (/\/node_modules\/(?:vue|@vue\/(?:runtime-core|runtime-dom|reactivity|shared))\//.test(module)) {
          assignments.set(module, 'vue-runtime')
          continue
        }
        if (/\/node_modules\/axios\//.test(module) || [
          'src/api/index.ts', 'src/api/authSession.ts',
          'src/standard/account/authRedirect.ts',
          'src/utils/bootPerf.ts', 'src/utils/browserDiagnostics.ts',
        ].some(file => module === root + file)) {
          assignments.set(module, 'http-client')
          continue
        }
        // React pages share these with the shell without importing its Vue Router dependencies.
        if (module === root + 'src/features/author-contact/useAuthorContact.ts') {
          assignments.set(module, 'author-contact-state')
          continue
        }
        if (module === root + 'src/features/account/AccountAvatar.tsx') {
          assignments.set(module, 'account-avatar')
          continue
        }
        // The React message metrics and the Vue conversation host use the same formatter.
        if (logicalKey(module) === '/lingnet/lingnet/web/numberFormat.ts') {
          assignments.set(module, 'lingnet-number-format')
          continue
        }
        if (['src/layout/AppGate.tsx', 'src/layout/renderMainFrame.ts'].some(file => module === root + file)) {
          assignments.set(module, 'react-shell')
          continue
        }
        // The native PDF view and the older readers share the React dock.
        // Keep it outside the Vue workspace chunk so neither entry owns the other.
        if (module === root + 'src/standard/library/library/ReaderDockLayout.tsx') {
          assignments.set(module, 'reader-dock')
          continue
        }
        // Paper readers share route, appearance and tool metadata without importing their parent entry.
        if (['src/standard/research/papers/paperDiscoveryData.ts', 'src/features/research/paper/paperToolDefinitions.ts',
          'src/features/research/paper/paperAppearance.ts', 'src/features/research/paper/paperBadges.ts',
          'src/features/research/paper/paperThreads.ts',
          'src/features/research/paper/PaperMetaHeader.tsx', 'src/features/research/paper/PaperBadgesView.tsx']
          .some(file => module === root + file)) {
          assignments.set(module, 'paper-reader-shared')
          continue
        }
        // The Codex history route, messages and chart share the transport and presentation model.
        if (['src/api/codexSessions.ts', 'src/standard/cluster/codex/historyIndex.ts',
          'src/standard/cluster/codex/historyColors.ts', 'src/standard/cluster/codex/historyMessageModel.ts']
          .some(file => module === root + file)) {
          assignments.set(module, 'codex-history-shared')
          continue
        }
        // Playback and the lazy transcript share fragment timing helpers.
        if (module === root + 'src/standard/video/video-study/seekFragments.ts') {
          assignments.set(module, 'video-seek-fragments')
          continue
        }
        if (['videoTimeline.ts', 'subtitleStage.ts'].some(file => module === root + 'src/standard/video/video-study/' + file)) {
          assignments.set(module, 'video-study-metadata')
          continue
        }
        // The toolbar and filter panels share icons. Keep their lazy entries
        // independent so the filters never import the route that mounts them.
        if (module === root + 'src/standard/finance/freebill/FreebillIcon.tsx') {
          assignments.set(module, 'freebill-icons')
          continue
        }
        if (assignments.has(module) || !getModuleInfo(module)?.isIncluded) continue
        if (/\.(?:css|scss|sass|less)(?:\?|$)/.test(module)) continue
        // Route declarations contain lazy imports, so they stay outside app-shared.
        // The shell and feature pages also read the registry and plugin metadata.
        if (['src/plugins/index.ts', 'src/router/appPageCatalog.ts', 'src/router/rootPageCatalog.ts', 'src/standard/index.ts']
          .some(file => module === root + file)) {
          assignments.set(module, 'page-catalog')
          continue
        }
        const sfc = module.split('?')[0]
        if (startup.has(module) && sfc.endsWith('.vue') && !sfc.includes('/node_modules/')) {
          assignments.set(module, named('component-', sfc))
          continue
        }
        const element = module.match(/\/node_modules\/element-plus\/es\/([^/]+)(?:\/([^/]+))?/)
        if (element) assignments.set(module, element[1] === 'components' ? `el-${element[2]}` : `el-${element[1]}`)
        else if (/\/node_modules\/(?:lodash-es|lodash)\//.test(module)) assignments.set(module, 'lodash')
        else if (/\/node_modules\/@element-plus\/icons-vue\//.test(module)) assignments.set(module, 'ui-icons')
        else if (/\/node_modules\/dayjs\//.test(module)) assignments.set(module, 'dayjs')
        else {
          // Shared third-party helpers need an explicit owner too. Otherwise
          // Rollup can put @vueuse's isClient in el-hooks while el-utils imports
          // it, creating a chunk cycle absent from the source module graph.
          // Limit ownership to UI helpers. Grouping every package also pulls
          // dynamically imported engines (for example Mermaid) into startup.
          const packageName = module.match(/\/node_modules\/(@vueuse\/(?:core|shared)|@floating-ui\/[^/]+|@popperjs\/core|@ctrl\/tinycolor)\//)?.[1]
          if (packageName) assignments.set(module, 'vendor-' + packageName.replace(/[@/]/g, '-'))
        }
      }
      // Component libraries have cycles (select/option, tooltip/popper). Keep
      // each cycle together so splitting cannot change initialization order.
      const edges = new Map<string, Set<string>>()
      for (const [module, owner] of assignments) {
        const targets = edges.get(owner) ?? new Set<string>()
        // Rollup also pulls unassigned helpers into these chunks. Follow those
        // helpers to the next explicit owner, or an indirect library cycle
        // (utils -> icon helper -> hooks -> utils) escapes the SCC merge.
        const pending = [...(getModuleInfo(module)?.importedIds ?? [])]
        const visited = new Set<string>()
        while (pending.length) {
          const dependency = pending.pop()!
          if (visited.has(dependency)) continue
          visited.add(dependency)
          const info = getModuleInfo(dependency)
          const other = assignments.get(dependency)
          if (other && other !== owner) targets.add(other)
          // Re-export barrels can be omitted while their bindings survive.
          else if (!other) pending.push(...(info?.importedIds ?? []))
        }
        edges.set(owner, targets)
      }
      let next = 0
      const indices = new Map<string, number>(), low = new Map<string, number>()
      const stack: string[] = [], active = new Set<string>(), aliases = new Map<string, string>()
      function visit(name: string) {
        indices.set(name, next); low.set(name, next++); stack.push(name); active.add(name)
        for (const dependency of edges.get(name) ?? []) {
          if (!indices.has(dependency)) { visit(dependency); low.set(name, Math.min(low.get(name)!, low.get(dependency)!)) }
          else if (active.has(dependency)) low.set(name, Math.min(low.get(name)!, indices.get(dependency)!))
        }
        if (low.get(name) === indices.get(name)) {
          const group: string[] = []
          let member: string
          do { member = stack.pop()!; active.delete(member); group.push(member) } while (member !== name)
          const canonical = group.sort()[0]
          for (const item of group) aliases.set(item, canonical)
        }
      }
      for (const name of edges.keys()) if (!indices.has(name)) visit(name)
      for (const [module, name] of assignments) assignments.set(module, aliases.get(name) ?? name)
    }
    return assignments?.get(id)
  }
}
