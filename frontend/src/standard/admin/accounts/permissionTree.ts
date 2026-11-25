import type { FeatureAccessTreeItem } from '@/api/access'
import { resolvePermissionState, type PermissionViewState } from '@/features/access/permissionState'

export function filterPermissionTree(items: FeatureAccessTreeItem[], states: ReadonlySet<PermissionViewState>): FeatureAccessTreeItem[] {
  return items.flatMap(item => {
    const children = filterPermissionTree(item.children, states)
    // Ancestors give matching rows their directory context.
    return children.length || states.has(resolvePermissionState(item)) ? [{ ...item, children }] : []
  })
}

export function indexPermissionTree(items: FeatureAccessTreeItem[]) {
  const nodes = new Map<string, FeatureAccessTreeItem>()
  const expandable = new Set<string>()
  const mismatched = new Set<string>()
  function visit(item: FeatureAccessTreeItem): Set<PermissionViewState> {
    nodes.set(item.key, item)
    if (item.children.length) expandable.add(item.key)
    const state = resolvePermissionState(item)
    const children = new Set(item.children.flatMap(child => [...visit(child)]))
    if ([...children].some(value => value !== state)) mismatched.add(item.key)
    children.add(state)
    return children
  }
  items.forEach(visit)
  return { nodes, expandable, mismatched }
}

const storageKey = 'admin.permissions.collapsedKeys.v1'

export function loadCollapsed(): ReadonlySet<string> | null {
  try {
    const stored = window.localStorage.getItem(storageKey)
    if (!stored) return null
    const parsed: unknown = JSON.parse(stored)
    return Array.isArray(parsed) ? new Set(parsed.filter((key): key is string => typeof key === 'string')) : null
  } catch {
    return null
  }
}

export function persistCollapsed(keys: ReadonlySet<string>) {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify([...keys]))
  } catch {
    // Collapse state remains usable when browser storage is disabled.
  }
}
