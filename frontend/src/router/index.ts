import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
  type RouteRecordNormalized,
  type RouteRecordRaw,
} from 'vue-router'

import { buildPermissionTitleSegments } from '@/features/access/permissionRegistry'
import {
  buildLegacyRedirectRoutes,
  buildMainPageRoutes,
  normalizeChildRoutes,
} from '@/router/pageRegistry'
import { legacyStandaloneLocation } from '@/router/uiPresentation'
import { useFeatureAccessStore } from '@/store/featureAccessStore'
import { useUserStore } from '@/store/userStore'
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf'
import { installRouteLoadRecovery } from '@/router/routeLoadRecovery'
import { installNavigationPending } from '@/router/navigationPending'
import { getMatchedPermissionKey, routeAccessStatus } from '@/router/routeAccess'

markBootPerf('router.module')

const MainLayout = () => import('@/layout/MainLayout.vue')

const normalizedMainChildRoutes = normalizeChildRoutes([
  ...buildMainPageRoutes(),
  ...buildLegacyRedirectRoutes('main'),
])

const routes: Array<RouteRecordRaw> = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/standard/account/authRoutes').then(module => module.loginRoute),
    meta: { requiresAuth: false, skipFeatureAccess: true },
  },
  {
    path: '/register',
    name: 'Register',
    component: () => import('@/standard/account/authRoutes').then(module => module.registerRoute),
    meta: { requiresAuth: false, skipFeatureAccess: true },
  },
  {
    path: '/403',
    name: 'Forbidden',
    component: () => import('@/standard/account/forbidden/route'),
    meta: { requiresAuth: false, skipFeatureAccess: true },
  },
  {
    path: '/kq5034/feedback',
    component: () => import('@/standard/attendance/feedback/route'),
    meta: { requiresAuth: false, skipFeatureAccess: true },
  },
  {
    path: '/attendance/:pathMatch(.*)*',
    redirect: to => ({ path: to.path.replace('/attendance', '/kq5034'), query: to.query, hash: to.hash }),
    meta: { requiresAuth: false, skipFeatureAccess: true },
  },
  ...buildLegacyRedirectRoutes('root'),
  {
    path: '/workbook/:workbookId',
    component: MainLayout,
    meta: { requiresAuth: false, skipFeatureAccess: true, pageLayout: 'workspace', defaultUi: 1, supportsContentOnly: true },
    children: [
      {
        path: '',
        name: 'PublicWorkbookResource',
        component: () => markBootPerfAsync('route.public-workbook-resource.import', () => import('@/standard/notes/resource-view/page.vue')),
        meta: { requiresAuth: false, skipFeatureAccess: true },
      },
    ],
  },
  {
    path: '/kq5034/workbook/:workbookId',
    component: MainLayout,
    meta: { requiresAuth: false, skipFeatureAccess: true, pageLayout: 'workspace', defaultUi: 0, supportsContentOnly: true },
    children: [
      {
        path: '',
        name: 'IndependentAttendanceWorkbookResource',
        component: () => markBootPerfAsync('route.attendance-workbook-resource.import', () => import('@/standard/notes/resource-view/page.vue')),
        meta: { requiresAuth: false, skipFeatureAccess: true },
      },
    ],
  },
  {
    path: '/sheet/:sheetId',
    component: MainLayout,
    meta: { requiresAuth: false, skipFeatureAccess: true, pageLayout: 'workspace', defaultUi: 1, supportsContentOnly: true },
    children: [
      {
        path: '',
        name: 'PublicSheetResource',
        component: () => markBootPerfAsync('route.public-sheet-resource.import', () => import('@/standard/notes/resource-view/page.vue')),
        meta: { requiresAuth: false, skipFeatureAccess: true },
      },
    ],
  },
  {
    path: '/kq5034/sheet/:sheetId',
    component: MainLayout,
    meta: { requiresAuth: false, skipFeatureAccess: true, pageLayout: 'workspace', defaultUi: 0, supportsContentOnly: true },
    children: [
      {
        path: '',
        name: 'IndependentAttendanceSheetResource',
        component: () => markBootPerfAsync('route.attendance-sheet-resource.import', () => import('@/standard/notes/resource-view/page.vue')),
        meta: { requiresAuth: false, skipFeatureAccess: true },
      },
    ],
  },
  {
    path: '/doc/:noteId',
    component: MainLayout,
    meta: { requiresAuth: false, skipFeatureAccess: true, pageLayout: 'workspace', defaultUi: 1 },
    children: [
      {
        path: '',
        name: 'NoteDocResource',
        component: () => import('@/standard/notes/doc-view/page.vue'),
        meta: { requiresAuth: false, skipFeatureAccess: true },
      },
    ],
  },
  {
    path: '/reader',
    component: MainLayout,
    meta: { requiresAuth: false, skipFeatureAccess: true, pageLayout: 'workspace', defaultUi: 1, supportsContentOnly: true },
    children: [{ path: '', name: 'ReaderWorkspace', component: () => import('@/standard/library/workspace/page.vue'), meta: { requiresAuth: false, skipFeatureAccess: true } }],
  },
  {
    path: '/fanxiu-resource/:resourceType/:resourceId',
    component: MainLayout,
    meta: { requiresAuth: false, skipFeatureAccess: true, defaultUi: 1 },
    children: [
      {
        path: '',
        name: 'FanxiuResource',
        component: () => import('@/standard/fanxiu/resource-view/page.vue'),
        meta: { requiresAuth: false, skipFeatureAccess: true },
      },
    ],
  },
  {
    path: '/standalone/:pathMatch(.*)*',
    redirect: legacyStandaloneLocation,
    meta: { requiresAuth: false, skipFeatureAccess: true },
  },
  {
    path: '/',
    component: MainLayout,
    meta: { requiresAuth: false },
    children: normalizedMainChildRoutes,
  },
]

markBootPerf('router.before-create')
const router = createRouter({
  history: createWebHistory(),
  routes,
})
installNavigationPending(router)
installRouteLoadRecovery(router)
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

function startupPhase(text: string) {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('codeyun:startup-phase', { detail: text }))
  }
}

const routeLoaders = new WeakSet<Function>()

function preloadRouteComponents(to: RouteLocationNormalized) {
  for (const record of to.matched) {
    const components = record.components
    if (!components) continue
    for (const [name, component] of Object.entries(components)) {
      if (typeof component !== 'function' || 'displayName' in component || 'props' in component || '__vccOpts' in component) continue
      if (!routeLoaders.has(component)) {
        let pending: Promise<unknown> | undefined
        const load = () => pending ??= Promise.resolve().then(component as () => Promise<unknown>).catch(error => {
          pending = undefined
          throw error
        })
        routeLoaders.add(load)
        components[name] = load as typeof component
      }
      void (components[name] as () => Promise<unknown>)().catch(() => undefined)
    }
  }
}

router.beforeEach(async (to) => {
  // 状态只属于本次导航，不修改共享的路由记录；保留目标 URL 展示拒绝访问页。
  to.meta.accessDenied = false
  markBootPerf('router.beforeEach.start', { path: to.fullPath, name: String(to.name ?? '') })
  const userStore = useUserStore()
  const featureAccessStore = useFeatureAccessStore()

  if (userStore.isAuthenticated && (to.name === 'Login' || to.name === 'Register')) {
    return { name: 'Home' }
  }

  if (to.matched.some((record) => record.meta.requiresAuth || record.meta.requiresAdmin) && !userStore.isAuthenticated) {
    return { name: 'Login' }
  }

  if (routeAccessStatus(to, userStore, featureAccessStore) === 'unverified') {
    preloadRouteComponents(to)
    startupPhase('正在确认页面访问权限。')
    try {
      await featureAccessStore.ensureVerified()
    } catch (error) {
      console.warn('Failed to verify feature access context:', error)
    }
  }

  to.meta.accessDenied = routeAccessStatus(to, userStore, featureAccessStore) === 'denied'
  markBootPerf('router.beforeEach.end', { path: to.fullPath })
  startupPhase('正在准备页面。')
  return true
})

router.afterEach((to) => {
  document.title = buildDocumentTitle(to)
  markBootPerf('router.afterEach', { path: to.fullPath, name: String(to.name ?? '') })
})

export default router
