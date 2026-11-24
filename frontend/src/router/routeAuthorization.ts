import type { RouteLocationNormalized, Router } from 'vue-router'
import { markBootPerf } from '@/utils/bootPerf'
import { routeAccessStatus } from './routeAccess'

interface AuthorizationSource {
  user: () => Parameters<typeof routeAccessStatus>[1]
  access: () => Parameters<typeof routeAccessStatus>[2]
  ensureVerified: () => Promise<void>
}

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

export function installRouteAuthorization(router: Router, source: AuthorizationSource) {
  return router.beforeEach(async (to) => {
    // 状态只属于本次导航，不修改共享的路由记录；保留目标 URL 展示拒绝访问页。
    to.meta.accessDenied = false
    markBootPerf('router.beforeEach.start', { path: to.fullPath, name: String(to.name ?? '') })

    if (source.user().isAuthenticated && (to.name === 'Login' || to.name === 'Register')) {
      return { name: 'Home' }
    }

    if (to.matched.some((record) => record.meta.requiresAuth || record.meta.requiresAdmin) && !source.user().isAuthenticated) {
      return { name: 'Login' }
    }

    if (routeAccessStatus(to, source.user(), source.access()) === 'unverified') {
      preloadRouteComponents(to)
      startupPhase('正在确认页面访问权限。')
      try {
        await source.ensureVerified()
      } catch (error) {
        console.warn('Failed to verify feature access context:', error)
      }
    }

    to.meta.accessDenied = routeAccessStatus(to, source.user(), source.access()) === 'denied'
    markBootPerf('router.beforeEach.end', { path: to.fullPath })
    startupPhase('正在准备页面。')
    return true
  })
}
