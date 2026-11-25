import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
  type RouteRecordNormalized,
  type RouteRecordRaw,
  type RouterHistory,
} from 'vue-router'

import { buildPermissionTitleSegments } from '@/features/access/permissionRegistry'
import {
  buildLegacyRedirectRoutes,
  buildMainPageRoutes,
  normalizeChildRoutes,
} from '@/router/pageRegistry'
import { markBootPerf } from '@/utils/bootPerf'
import { installRouteLoadRecovery } from '@/router/routeLoadRecovery'
import { installNavigationPending } from '@/router/navigationPending'
import { getMatchedPermissionKey } from '@/router/routeAccess'
import { rootReactRoute } from '@/router/reactRoute'
import { rootPages } from '@/router/rootPageCatalog'

markBootPerf('router.module')

// Keep existing nested route depth. The React host owns visual layout and the legacy outlet supplies Vue Router context.
const mainFrameOutlet = { name: 'MainFrameRouteDepth', render: () => null }
export const usesMainFrame = (route: RouteLocationNormalized) => route.matched[0]?.components?.default === mainFrameOutlet

const normalizedMainChildRoutes = normalizeChildRoutes([
  ...buildMainPageRoutes(),
  ...buildLegacyRedirectRoutes('main'),
])

const routes: Array<RouteRecordRaw> = [
  ...rootPages.map(({ path, name, load }) => ({ path, name, ...rootReactRoute(load) })),
  ...buildLegacyRedirectRoutes('root'),
  {
    path: '/',
    component: mainFrameOutlet,
    meta: { requiresAuth: false },
    children: normalizedMainChildRoutes,
  },
]

export default function createCodeYunRouter(history: RouterHistory = createWebHistory()) {
  markBootPerf('router.before-create')
  const router = createRouter({
    history,
    routes,
  })
  installNavigationPending(router)
  installRouteLoadRecovery(router, route => usesMainFrame(route) && !route.meta.reactRoute)
  markBootPerf('router.after-create')

  function getDocumentTitleSegments(to: RouteLocationNormalized): string[] {
    const permissionKey = getMatchedPermissionKey(to)
    if (!permissionKey) {
      return []
    }
    return buildPermissionTitleSegments(permissionKey, { omitRoot: true })
  }

  function buildDocumentTitle(to: RouteLocationNormalized): string {
    const segments = getDocumentTitleSegments(to)
    if (segments.length === 0) {
      return 'CodeYun'
    }
    return `${segments.join('/')} - CodeYun`
  }

  function shouldCheckFeatureAccess(route: RouteRecordNormalized): boolean {
    // 兼容地址不渲染页面；Vue Router 在目标路由上执行守卫，由目标承担权限校验。
    if (route.redirect) {
      return false
    }
    if (route.meta.skipFeatureAccess) {
      return false
    }
    if (!route.name && route.children.length > 0) {
      return false
    }
    return true
  }

  function assertFeatureAccessRouteCoverage() {
    const uncoveredRoutes = router.getRoutes()
      .filter((route) => shouldCheckFeatureAccess(route))
      .filter((route) => !getMatchedPermissionKey({
        matched: [route],
        path: route.path,
      }))
      .map((route) => route.path)

    if (uncoveredRoutes.length > 0) {
      throw new Error(`以下路由缺少权限映射：${uncoveredRoutes.join(', ')}`)
    }
  }

  assertFeatureAccessRouteCoverage()
  markBootPerf('router.access-coverage-ready')

  router.afterEach((to) => {
    document.title = buildDocumentTitle(to)
    markBootPerf('router.afterEach', { path: to.fullPath, name: String(to.name ?? '') })
  })

  return router
}
