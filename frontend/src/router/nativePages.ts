import { findPermissionKeyByRoutePath } from '@/features/access/permissionRegistry'
import type { MainFrameRoute } from '@/layout/renderMainFrame'
import { pageRegistry } from './appPageCatalog'
import { createCanonicalMatcher } from './canonicalPaths'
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

// Match all canonical pages before choosing a renderer so a React parameter
// cannot shadow a more specific legacy page.
const matchCanonicalPage = createCanonicalMatcher(pageRegistry)

/** Canonical React destinations after compatibility redirects are resolved. */
export function findNativePage(url: URL): NativePage | undefined {
  const normalized = url.pathname.replace(/\/$/, '').toLowerCase() || '/'
  const root = rootPages.find(page => page.path === normalized)
  const match = root ? undefined : matchCanonicalPage(url.pathname)
  const page = match?.page.react ? match.page : undefined
  if (!root && !page) return undefined

  const meta: NativeMeta = root ? { skipFeatureAccess: true } : {
    requiresAuth: page?.requiresAuth,
    requiresAdmin: page?.requiresAdmin,
    permissionKey: page?.permissionKey ?? findPermissionKeyByRoutePath(normalized) ?? undefined,
    skipFeatureAccess: page?.skipFeatureAccess,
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
    params: match?.params ?? {},
    hash: url.hash,
    meta,
    matched: [{ meta }],
    menuPath: page?.menuPath === undefined ? page?.canonicalPath : page.menuPath,
    rootPage: root?.load,
  }
}
