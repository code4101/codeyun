import { buildPermissionRegistryTree } from './permissionRegistry'
import type { FeatureAccessFlatItem } from '@/api/access'
import type {
  FeatureDirectoryMenuItemDefinition,
  FeaturePermissionTreeNode,
} from './permissionRegistryTypes'
import { pageRegistry } from '@/router/appPageCatalog'
import { accountMenuPath } from '@/features/account/navigationPreferences'
import { isIPad } from '@/utils/ipad'

import type { AppDirectoryNode } from './directoryTree'

export interface AppDirectoryVisibilityContext {
  layout?: Record<string, FeatureAccessFlatItem>
  isAllowed: (permissionKey: string) => boolean
  isAuthenticated: boolean
  isAdmin: boolean
}

function getRawMenuItems(node: FeaturePermissionTreeNode): FeatureDirectoryMenuItemDefinition[] {
  return node.menu_items ?? node.menu_paths.map((path) => ({ path }))
}

function canShowMenuPath(
  path: string,
  context: Pick<AppDirectoryVisibilityContext, 'isAuthenticated' | 'isAdmin'>,
) {
  const page = pageRegistry.find((item) => (item.menuPath ?? item.canonicalPath) === path)
  if (page?.ipadOnly && !isIPad) return false
  if (!page) {
    return true
  }
  if (page.requiresAdmin && !context.isAdmin) {
    return false
  }
  if (page.requiresAuth && !context.isAuthenticated) {
    return false
  }
  return true
}

function projectVisibleNode(
  node: FeaturePermissionTreeNode,
  context: AppDirectoryVisibilityContext,
): AppDirectoryNode | null {
  // Denied features leave the menu entirely; they are not rendered as disabled rows.
  if (context.layout?.[node.key]?.visible === false || !context.isAllowed(node.key)) {
    return null
  }

  const menuItems = getRawMenuItems(node)
    .filter((item) => canShowMenuPath(item.path, context))
    .map((item) => ({
      path: item.path,
      title: item.title ?? node.title,
    }))
  const children = node.children
    .map((child) => projectVisibleNode(child, context))
    .filter((child): child is AppDirectoryNode => child !== null)

  if (menuItems.length === 0 && children.length === 0) {
    return null
  }

  return {
    key: node.key,
    title: node.title,
    icon: node.menu_icon,
    slot: node.menu_slot ?? 'main',
    menuItems,
    // Once a page owns subpages, keep that hierarchy visible in the sidebar.
    menuItemsInline: Boolean(node.menu_items_inline) && children.length === 0,
    children,
  }
}

export function buildVisibleAppDirectory(context: AppDirectoryVisibilityContext) {
  return buildPermissionRegistryTree(context.layout)
    .map((node) => projectVisibleNode(node, context))
    .filter((node): node is AppDirectoryNode => node !== null)
}

/** Apply account preferences to nodes already projected through site visibility and access rules. */
export function filterPersonalNavigation(nodes: AppDirectoryNode[], hidden: Record<string, string>): AppDirectoryNode[] {
  const hasHidden = (key: string) => Object.prototype.hasOwnProperty.call(hidden, key)
  return nodes.flatMap(node => {
    if (hasHidden(`node:${node.key}`)) return []
    const menuItems = node.menuItems.filter(item => item.path === accountMenuPath || !hasHidden(`path:${item.path}`))
    const children = filterPersonalNavigation(node.children, hidden)
    return menuItems.length || children.length ? [{ ...node, menuItems, children }] : []
  })
}
