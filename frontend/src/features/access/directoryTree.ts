import type { FeatureDirectoryMenuIcon } from './permissionRegistryTypes'

export interface AppDirectoryMenuItem {
  path: string
  title: string
}

export interface AppDirectoryNode {
  key: string
  title: string
  icon?: FeatureDirectoryMenuIcon
  slot: 'main' | 'footer'
  menuItems: AppDirectoryMenuItem[]
  disabled?: boolean
  menuItemsInline: boolean
  children: AppDirectoryNode[]
}

export function isDirectorySubmenu(node: AppDirectoryNode) {
  return !node.menuItemsInline && (node.children.length > 0 || node.menuItems.length > 1)
}

export function getDirectoryNodeEntryPath(node: AppDirectoryNode) {
  return node.menuItems[0]?.path ?? null
}

export function findDirectoryNodeByMenuPath(
  nodes: AppDirectoryNode[],
  menuPath: string,
): AppDirectoryNode | null {
  for (const node of nodes) {
    if (node.menuItems.some((item) => item.path === menuPath)) {
      return node
    }
    const childMatch = findDirectoryNodeByMenuPath(node.children, menuPath)
    if (childMatch) {
      return childMatch
    }
  }
  return null
}

export function getDirectoryOpenKeys(nodes: AppDirectoryNode[], menuPath: string) {
  const openKeys: string[] = []

  const visit = (node: AppDirectoryNode, ancestors: string[]): boolean => {
    const nodeIsSubmenu = isDirectorySubmenu(node)
    const nextAncestors = nodeIsSubmenu ? [...ancestors, node.key] : ancestors
    if (node.menuItems.some((item) => item.path === menuPath)) {
      openKeys.push(...ancestors)
      if (nodeIsSubmenu) {
        openKeys.push(node.key)
      }
      return true
    }
    for (const child of node.children) {
      if (visit(child, nextAncestors)) {
        return true
      }
    }
    return false
  }

  for (const node of nodes) {
    if (visit(node, [])) {
      break
    }
  }
  return Array.from(new Set(openKeys))
}

export function getDirectoryActiveKey(nodes: AppDirectoryNode[], menuPath: string) {
  const node = findDirectoryNodeByMenuPath(nodes, menuPath)
  return node && isDirectorySubmenu(node) ? node.key : menuPath
}
