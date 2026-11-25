import { createElement } from 'react'
import type { Root } from 'react-dom/client'
import { computed, ref, shallowRef, watch, watchEffect } from 'vue'
import { AppGate } from './layout/AppGate'
import { createMainFrameRenderer } from './layout/renderMainFrame'
import createCodeYunRouter, { usesMainFrame } from './router'
import type { RouterHistory } from 'vue-router'
import type { MainSessions } from './layout/mainSessions'
import { readFeatureAccess } from '@/features/access/featureAccessSession'
import { openAuthorContact } from '@/features/author-contact/useAuthorContact'
import { getAppGateState } from '@/router/appGateState'
import { pendingNavigation } from '@/router/navigationPending'
import { installRouteAuthorization } from '@/router/routeAuthorization'
import { loadedReactRoute, type RootReactRouteServices } from '@/router/reactRoute'
import { finishRouteLoad, recoverRouteLoadError, reloadCurrentPage, routeLoadError } from '@/router/routeLoadRecovery'
import { markBootPerf } from '@/utils/bootPerf'
import { resetNoteTypePaletteState } from '@/features/notes/noteTypePaletteState'
import { authRedirectPath } from '@/standard/account/authRedirect'
import { getMatchedMenuPath } from '@/router/pageRegistry'

export function startLegacyNavigation(sessions: MainSessions, history: RouterHistory, root: Root, target?: { path: string; replace: boolean }) {
  markBootPerf('main.module')
  const router = createCodeYunRouter(history)
  const pageTarget = shallowRef<HTMLDivElement | null>(null)
  const pagePending = ref(false)
  const legacyReady = ref(false)
  const { account: session, permissions } = sessions
  const account = shallowRef(session.getSnapshot())
  const isAuthenticated = computed(() => Boolean(account.value.token))
  const permissionState = shallowRef(permissions.getSnapshot())
  const featureAccess = computed(() => readFeatureAccess(permissionState.value))
  permissions.subscribe(() => { permissionState.value = permissions.getSnapshot() })
  session.subscribe(() => { account.value = session.getSnapshot() })
  const route = router.currentRoute
  const reactRootLoader = computed(() => route.value.meta.reactRootRoute)
  const gate = computed(() => getAppGateState(route.value, { isAuthenticated: isAuthenticated.value }, featureAccess.value, routeLoadError.value))
  const frameActive = computed(() => gate.value === 'allowed' && usesMainFrame(route.value))
  const legacyTarget = computed(() => frameActive.value && !route.value.meta.reactRoute ? pageTarget.value : null)
  const renderMainFrame = createMainFrameRenderer({
    push: path => { void router.push(path) },
    replace: path => { void router.replace(path) },
    resolve: path => router.resolve(path).href,
    beforeLeave: guard => router.beforeEach((to, from) => to.fullPath === from.fullPath || guard(to.fullPath)),
  }, sessions, target => {
    pageTarget.value = target
    if (!target) pagePending.value = false
  })
  installRouteAuthorization(router, {
    user: () => ({ isAuthenticated: Boolean(session.getSnapshot().token) }),
    access: () => readFeatureAccess(permissions.getSnapshot()),
    ensureVerified: permissions.ensureVerified,
  })

  watch(
    () => account.value.token,
    token => {
      if (!token) resetNoteTypePaletteState()
    },
    { immediate: true }
  )

  watch(() => frameActive.value && route.value.query.contact === 'author', open => {
    if (!open) return
    openAuthorContact()
    const { path, query: { contact: _, ...query }, hash } = route.value
    void router.replace({ path, query, hash })
  }, { immediate: true })

  let legacyLoad: Promise<void> | undefined
  watchEffect(() => {
    if (!legacyTarget.value || legacyReady.value || legacyLoad) return
    legacyLoad = import('./layout/mountLegacyApp').then(({ mountLegacyApp }) => {
      if (!legacyTarget.value) return
      mountLegacyApp({ router, account: session, permissions, target: legacyTarget, setPending: pending => { pagePending.value = pending } })
      legacyReady.value = true
    }).catch(error => {
      if (legacyTarget.value) recoverRouteLoadError(error, route.value.fullPath)
    }).finally(() => { legacyLoad = undefined })
  })

  // A retry of a legacy entry stays recorded across router commit until the actual outlet loads.
  watch([route, gate, legacyReady], ([current, state, outletReady]) => {
    if (usesMainFrame(current) && !current.meta.reactRoute && (state === 'denied' || (state === 'allowed' && outletReady))) finishRouteLoad(history.replace)
  }, { flush: 'post' })

  async function retryAccess() {
    try { await permissions.ensureVerified() }
    catch { /* The access session supplies the visible error. */ }
  }

  // The HTML shell and the first route share the document's navigation clock.
  const startedAt = ref(0)
  const goBack = () => router.back()
  const goToAccountEntry = () => {
    void router.push({ name: isAuthenticated.value ? 'Home' : 'Login' })
  }

  const authenticate: RootReactRouteServices['authenticate'] = async (mode, values) => {
    if (account.value.loading) return '账号请求正在处理，请稍候'
    const current = route.value
    const { username, password, email, nickname, phone } = values
    const success = mode === 'login'
      ? await session.login(username, password)
      : await session.register(username, password, email, nickname, phone)
    if (!success) {
      return account.value.error || (mode === 'login' ? '登录失败' : '注册失败')
    }
    if (route.value === current) {
      const redirect = mode === 'login' ? current.query.redirect : undefined
      void router.push(authRedirectPath(redirect, window.location.origin))
    }
    return null
  }

  const navigate = (path: string) => { void router.push(path) }

  // Keep the HTML shell until the first navigation is complete. Mounting earlier
  // briefly renders an empty router-view and replaces it with a second loading screen.
  const mount = () => {
    markBootPerf('main.before-mount')
    markBootPerf('main.after-mount')
    watch(() => route.value.fullPath, () => { startedAt.value = performance.now() }, { flush: 'sync' })
    watch(() => account.value.token, (_token, previous) => {
      if (gate.value === 'loading' && (previous !== undefined || !featureAccess.value.error)) void retryAccess()
    }, { immediate: true })
    watchEffect(() => {
      const current = route.value
      const ready = current.matched.length > 0
      const access = featureAccess.value
      const detail = access.error
        ? (access.isVerificationPending ? '正在重试权限检查。' : access.error)
        : ready ? `路由已匹配：${current.fullPath}` : '首次打开时正在确认访问权限并加载页面。'
      const loader = reactRootLoader.value
      const rootPage = gate.value === 'allowed' && loader
        ? createElement(loadedReactRoute(loader), {
          key: String(current.name ?? current.path),
          isAuthenticated: isAuthenticated.value,
          goBack, goToAccountEntry, navigate, authenticate,
        })
        : null
      const loading = pendingNavigation.value ? 'navigation'
        : !current.meta.reactRoute && (!legacyReady.value || !pageTarget.value || pagePending.value) ? 'page' : null
      root.render(createElement(AppGate, {
        state: gate.value,
        isAuthenticated: isAuthenticated.value,
        routeError: routeLoadError.value,
        phase: ready ? '正在确认页面访问权限。' : '正在准备页面。',
        detail,
        startedAt: startedAt.value,
        rootPage,
        mainFrame: frameActive.value ? renderMainFrame({
          ...current,
          meta: { ...current.meta, pageLayout: current.meta.pageLayout === 'workspace' ? 'workspace' : 'document' },
          menuPath: getMatchedMenuPath(current),
        }, loading) : null,
        retryAccess,
        reload: reloadCurrentPage,
        goBack,
        goToAccountEntry,
      }))
    }, { flush: 'post' })
  }
  async function begin() {
    await router.push(history.location)
    if (target) await (target.replace ? router.replace(target.path) : router.push(target.path))
  }
  void begin().then(mount, mount)
}
