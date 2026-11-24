import { findPermissionKeyByRoutePath } from '@/features/access/permissionRegistry'
import type { MainFrameRoute } from '@/layout/renderMainFrame'
import { pageRegistry } from './appPageCatalog'
import type { ReactRouteLoader, RootReactRouteServices } from './reactRoute'
import { rootPages } from './rootPageCatalog'
import { readBrowserQuery } from './resolveCompatibility'

type NativeMeta = MainFrameRoute['meta'] & Readonly<Record<string, unknown>> & {
  requiresAuth?: boolean
  requiresAdmin?: boolean
  permissionKey?: string
  skipFeatureAccess?: boolean
}

export interface NativePage extends MainFrameRoute {
  meta: NativeMeta
  matched: { meta: NativeMeta }[]
  rootPage?: ReactRouteLoader<RootReactRouteServices>
}

/** Exact paths from the canonical catalog after compatibility redirects are resolved. */
export function findNativePage(url: URL): NativePage | undefined {
  const normalized = url.pathname.replace(/\/$/, '').toLowerCase() || '/'
  const root = rootPages.find(page => page.path === normalized)
  const page = pageRegistry.find(page => page.react && page.canonicalPath === normalized)
  if (!root && !page) return undefined

  const meta: NativeMeta = root ? { skipFeatureAccess: true } : {
    requiresAuth: page?.requiresAuth,
    requiresAdmin: page?.requiresAdmin,
    permissionKey: page?.permissionKey ?? findPermissionKeyByRoutePath(normalized) ?? undefined,
    reactRoute: page?.react,
    defaultUi: page?.defaultUi,
    supportsContentOnly: page?.supportsContentOnly,
    pageLayout: page?.pageLayout,
  }
  return {
    path: url.pathname,
    fullPath: url.pathname + url.search + url.hash,
    name: root?.name ?? page?.routeName,
    query: readBrowserQuery(url.search),
    meta,
    matched: [{ meta }],
    menuPath: page?.menuPath ?? page?.canonicalPath,
    rootPage: root?.load,
  }
}
