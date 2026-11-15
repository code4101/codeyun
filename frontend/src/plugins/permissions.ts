import type { FeaturePermissionNodeDefinition } from '@/features/access/permissionRegistryTypes'

// Permission data is used by shared components. It must not depend on the route
// registry that embeds dynamic imports of every plugin page.
type PluginPermissionRegistryModule = FeaturePermissionNodeDefinition[] | { nodes?: FeaturePermissionNodeDefinition[] }
const pluginPermissionFiles = import.meta.glob<{ default: PluginPermissionRegistryModule }>(
  './modules/*/permissionRegistry.json', { eager: true },
)
export const pluginPermissionNodes: FeaturePermissionNodeDefinition[] = Object.values(pluginPermissionFiles).flatMap(({ default: value }) =>
  Array.isArray(value) ? value : value.nodes ?? [],
)
