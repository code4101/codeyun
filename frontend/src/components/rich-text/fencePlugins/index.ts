import type { FencePlugin } from './types'
import { normalizeFenceLanguage, pickFencePlugin } from './registry'

export { default as FencePluginView } from './FencePluginView'
export { normalizeFenceLanguage, pickFencePlugin } from './registry'
export type { FencePlugin, FencePluginProps } from './types'

// Descriptors are discovered at build time; their heavy components stay lazy.
const pluginModules = import.meta.glob<{ default?: FencePlugin }>('./plugins/*/plugin.ts', { eager: true })

export const fencePlugins: readonly FencePlugin[] = Object.values(pluginModules)
  .map(module => module.default)
  .filter((plugin): plugin is FencePlugin => Boolean(plugin))

const resolved = new Map<string, FencePlugin | undefined>()

export function resolveFencePlugin(language: string): FencePlugin | undefined {
  const key = normalizeFenceLanguage(language)
  if (!resolved.has(key)) resolved.set(key, pickFencePlugin(fencePlugins, key))
  return resolved.get(key)
}
