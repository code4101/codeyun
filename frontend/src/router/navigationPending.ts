import { shallowRef } from 'vue'
import type { RouteLocationNormalized, Router } from 'vue-router'

// Keep the original route object so an older cancelled navigation cannot clear a newer one.
export const pendingNavigation = shallowRef<RouteLocationNormalized | null>(null)

export function installNavigationPending(router: Router) {
  router.beforeEach((to, from) => {
    // Query and hash changes often update the current workspace in place.
    pendingNavigation.value = from.matched.length && to.path !== from.path ? to : null
  })
  router.afterEach((to) => {
    if (pendingNavigation.value === to) pendingNavigation.value = null
  })
  router.onError((_error, to) => {
    if (pendingNavigation.value === to) pendingNavigation.value = null
  })
}
