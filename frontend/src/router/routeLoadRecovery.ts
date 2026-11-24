import { ref } from 'vue'
import type { RouteLocationNormalizedLoaded, Router } from 'vue-router'
import { finishRouteLoad, recoverRouteResource } from './routeResourceRecovery'

export { finishRouteLoad }
export const routeLoadError = ref('')

export function clearRouteLoadError() {
  routeLoadError.value = ''
}

export function recoverRouteLoadError(error: unknown, targetPath: string) {
  recoverRouteResource(error, targetPath, message => { routeLoadError.value = message })
}

export function installRouteLoadRecovery(router: Router, awaitOutlet?: (to: RouteLocationNormalizedLoaded) => boolean) {
  router.beforeEach(() => {
    clearRouteLoadError()
    return true
  })

  router.afterEach((to, _from, failure) => {
    if (failure) return
    clearRouteLoadError()
    if (!awaitOutlet?.(to)) finishRouteLoad(path => router.options.history.replace(path))
  })

  router.onError((error, to) => recoverRouteLoadError(error, to.fullPath))
}

export function reloadCurrentPage() {
  window.location.reload()
}
