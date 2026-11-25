import type {
  RouteLocationNormalizedLoaded,
  RouteRecordRaw,
} from 'vue-router'

import { findPermissionKeyByRoutePath } from '@/features/access/permissionRegistry'
import type { AppPageDefinition } from '@/router/pageRegistryTypes'
import { pageRegistry } from './appPageCatalog'
import { resolveReactRouteComponent } from './reactRoute'

import { compatibilityRoutes, type CompatibilityRoute } from './compatibilityRoutes'
import { compatibilityPattern, resolveCompatibilityTarget } from './resolveCompatibility'

export const pageRegistryByName = new Map(
  pageRegistry.map((page) => [page.routeName, page] as const),
)

export function getPageCanonicalPath(routeName: string): string | null {
  return pageRegistryByName.get(routeName)?.canonicalPath ?? null
}

export function requirePageCanonicalPath(routeName: string): string {
  const path = getPageCanonicalPath(routeName)
  if (!path) {
    throw new Error(`未找到页面路径定义：${routeName}`)
  }
  return path
}

export function getPageMenuPath(routeName: string): string | null {
  const page = pageRegistryByName.get(routeName)
  if (!page) {
    return null
  }
  return page.menuPath ?? page.canonicalPath
}

export function requirePageMenuPath(routeName: string): string {
  const path = getPageMenuPath(routeName)
  if (!path) {
    throw new Error(`未找到页面菜单路径定义：${routeName}`)
  }
  return path
}

function canonicalPathToChildPath(canonicalPath: string): string {
  return canonicalPath === '/' ? '' : canonicalPath.replace(/^\//, '')
}

function joinCanonicalPath(parentPath: string, childPath: string): string {
  if (!childPath) {
    return parentPath || '/'
  }
  if (childPath.startsWith('/')) {
    return childPath
  }
  const base = parentPath === '/' ? '' : parentPath
  return `${base}/${childPath}`.replace(/\/+/g, '/')
}

export function buildMainPageRoutes(
  pages: AppPageDefinition[] = pageRegistry,
): RouteRecordRaw[] {
  return pages.map((page) => ({
    path: canonicalPathToChildPath(page.canonicalPath),
    name: page.routeName,
    component: page.react ? resolveReactRouteComponent(page.react) : page.component,
    meta: {
      ...(page.react ? { reactRoute: page.react } : {}),
      pageLayout: page.pageLayout ?? 'document',
      ...(page.permissionKey ? { permissionKey: page.permissionKey } : {}),
      ...(page.skipFeatureAccess ? { skipFeatureAccess: true } : {}),
      requiresAuth: page.requiresAuth ?? false,
      ...(page.requiresAdmin ? { requiresAdmin: true } : {}),
      ...(page.menuPath === null ? {} : { menuPath: page.menuPath ?? page.canonicalPath }),
      ...(page.defaultUi !== undefined ? { defaultUi: page.defaultUi } : {}),
      ...(page.supportsContentOnly ? { supportsContentOnly: true } : {}),
    },
  }))
}

export function buildLegacyRedirectRoutes(
  scope: CompatibilityRoute['scope'],
  redirects: readonly CompatibilityRoute[] = compatibilityRoutes,
): RouteRecordRaw[] {
  return redirects
    .filter(rule => rule.scope === scope)
    .map(rule => {
      const path = compatibilityPattern(rule)
      return {
        path: scope === 'main' ? canonicalPathToChildPath(path) : path,
        ...(rule.aliases ? { alias: rule.aliases } : {}),
        redirect: to => resolveCompatibilityTarget(rule, to),
        meta: { requiresAuth: rule.requiresAuth ?? false, skipFeatureAccess: rule.skipFeatureAccess ?? false },
      }
    })
}

export function normalizeChildRoutes(
  routes: RouteRecordRaw[],
  parentCanonicalPath = '/',
): RouteRecordRaw[] {
  return routes.map((route) => {
    const canonicalPath = joinCanonicalPath(parentCanonicalPath, route.path)
    const children = route.children ? normalizeChildRoutes(route.children, canonicalPath) : undefined
    const meta = {
      ...(route.meta ?? {}),
      canonicalPath,
      shell: 'main',
    } as Record<string, unknown>
    const inferredPermissionKey = typeof meta.permissionKey === 'string'
      ? meta.permissionKey
      : findPermissionKeyByRoutePath(canonicalPath)
    if (typeof inferredPermissionKey === 'string' && inferredPermissionKey) {
      meta.permissionKey = inferredPermissionKey
    }
    return {
      ...route,
      meta,
      children,
    } as RouteRecordRaw
  })
}

export function getMatchedMenuPath(
  route: Pick<RouteLocationNormalizedLoaded, 'matched' | 'path'>,
): string | null {
  const matchedMenuPath = [...route.matched]
    .reverse()
    .map((record) => {
      const menuPath = record.meta.menuPath
      return typeof menuPath === 'string' && menuPath ? menuPath : null
    })
    .find((menuPath) => menuPath !== null)

  if (matchedMenuPath) {
    return matchedMenuPath
  }

  const page = pageRegistry.find((item) => item.canonicalPath === route.path)
  if (!page) {
    return null
  }
  return page.menuPath ?? page.canonicalPath
}
