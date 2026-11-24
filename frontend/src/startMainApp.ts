import { createElement, type ReactElement } from 'react'
import { createRoot } from 'react-dom/client'
import { computed, createApp, h, ref, shallowRef, watch, watchEffect } from 'vue'
import { createPinia } from 'pinia'
import { contextMenuDirective } from './directives/contextMenu'
import './directives/contextMenu.css'
import './style.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import { AppGate } from './layout/AppGate'
import LegacyRouteOutlet from './layout/LegacyRouteOutlet.vue'
import { mainFrameHostKey } from './layout/mainFrameHost'
import router from './router'
import { configureSessionRefresh } from '@/api'
import { useUserStore } from '@/store/userStore'
import { useFeatureAccessStore } from '@/store/featureAccessStore'
import { getAppGateState } from '@/router/appGateState'
import { loadedReactRoute, type RootReactRouteServices } from '@/router/reactRoute'
import { reloadCurrentPage, routeLoadError } from '@/router/routeLoadRecovery'
import { markBootPerf } from '@/utils/bootPerf'
import { resetNoteTypePaletteState } from '@/features/notes/noteTypePaletteState'
import { authRedirectPath } from '@/standard/account/authRedirect'

markBootPerf('main.module')
const mainFrame = shallowRef<{ owner: symbol; view: ReactElement } | null>(null)
const outletPending = ref(false)
const app = createApp({
  render: () => h(LegacyRouteOutlet, {
    // Read the access gate during Vue rendering as well as during React commits.
    // The detached Vue tree supplies router context and legacy page instances.
    active: gate.value === 'allowed' && !reactRootLoader.value,
    onFallback: (visible: boolean) => { outletPending.value = visible },
  }),
})
app.provide(mainFrameHostKey, (owner, view) => {
  if (view) mainFrame.value = { owner, view }
  else if (mainFrame.value?.owner === owner) mainFrame.value = null
})
app.directive('context-menu', contextMenuDirective)
const pinia = createPinia()

markBootPerf('main.before-use')
app.use(pinia)
const userStore = useUserStore(pinia)
const featureAccess = useFeatureAccessStore(pinia)
const route = router.currentRoute
const reactRootLoader = computed(() => route.value.meta.reactRootRoute)
const gate = computed(() => getAppGateState(route.value, userStore, featureAccess, routeLoadError.value))
configureSessionRefresh(async () => await userStore.refreshAccessToken() ? userStore.token : null)
app.use(router)
markBootPerf('main.after-use')

// Restore the existing account session before mounting the main app.
userStore.initialize()
markBootPerf('main.user-store-initialized')

watch(
  () => userStore.token,
  token => {
    if (!token) resetNoteTypePaletteState()
  },
  { immediate: true }
)

async function retryAccess() {
  try { await featureAccess.ensureVerified() }
  catch { /* The access session supplies the visible error. */ }
}

// The HTML shell and the first route share the document's navigation clock.
const startedAt = ref(0)
const goBack = () => router.back()
const goToAccountEntry = () => {
  void router.push({ name: userStore.isAuthenticated ? 'Home' : 'Login' })
}

const authenticate: RootReactRouteServices['authenticate'] = async (mode, values) => {
  if (userStore.loading) return '账号请求正在处理，请稍候'
  const current = route.value
  const { username, password, email, nickname, phone } = values
  const success = mode === 'login'
    ? await userStore.login(username, password)
    : await userStore.register(username, password, email, nickname, phone)
  if (!success) {
    return typeof userStore.error === 'string' && userStore.error
      ? userStore.error
      : mode === 'login' ? '登录失败' : '注册失败'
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
  const container = document.getElementById('app')
  if (!container) throw new Error('缺少页面挂载点')
  markBootPerf('main.before-mount')
  const root = createRoot(container)
  app.mount(document.createElement('div'))
  markBootPerf('main.after-mount')
  watch(() => route.value.fullPath, () => { startedAt.value = performance.now() }, { flush: 'sync' })
  watch(() => userStore.token, (_token, previous, onCleanup) => {
    onCleanup(featureAccess.startContextUpdates())
    if (gate.value === 'loading' && (previous !== undefined || !featureAccess.error)) void retryAccess()
  }, { immediate: true })
  watchEffect(() => {
    const ready = route.value.matched.length > 0
    const detail = featureAccess.error
      ? (featureAccess.isVerificationPending ? '正在重试权限检查。' : featureAccess.error)
      : ready ? `路由已匹配：${route.value.fullPath}` : '首次打开时正在确认访问权限并加载页面。'
    const loader = reactRootLoader.value
    const rootPage = gate.value === 'allowed' && loader
      ? createElement(loadedReactRoute(loader), {
        key: String(route.value.name ?? route.value.path),
        isAuthenticated: userStore.isAuthenticated,
        goBack, goToAccountEntry, navigate, authenticate,
      })
      : null
    root.render(createElement(AppGate, {
      state: gate.value,
      isAuthenticated: userStore.isAuthenticated,
      routeError: routeLoadError.value,
      phase: ready ? '正在确认页面访问权限。' : '正在准备页面。',
      detail,
      startedAt: startedAt.value,
      outletPending: outletPending.value,
      rootPage,
      mainFrame: mainFrame.value?.view,
      retryAccess,
      reload: reloadCurrentPage,
      goBack,
      goToAccountEntry,
    }))
  }, { flush: 'post' })
}
void router.isReady().then(mount, mount) // Mount the recovery UI on navigation errors too.
