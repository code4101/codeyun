import { createElement } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'
import 'element-plus/theme-chalk/base.css'
import { AppGate } from './layout/AppGate'
import { createMainFrameRenderer } from './layout/renderMainFrame'
import { startMainSessions } from './layout/mainSessions'
import { readFeatureAccess } from '@/features/access/featureAccessSession'
import { buildPermissionTitleSegments } from '@/features/access/permissionRegistry'
import { openAuthorContact } from '@/features/author-contact/useAuthorContact'
import { getAppGateState } from '@/router/appGateState'
import { createBrowserHistory } from '@/router/browserHistory'
import { findNativePage, type NativePage } from '@/router/nativePages'
import { loadedReactRoute, loadReactRoute, type RootReactRouteServices } from '@/router/reactRoute'
import { getMatchedPermissionKey } from '@/router/routeAccess'
import { compatibilityHref, followCompatibilityUrl } from '@/router/resolveCompatibility'
import { finishRouteLoad, recoverRouteResource } from '@/router/routeResourceRecovery'
import { authRedirectPath } from '@/standard/account/authRedirect'
import { markBootPerf } from '@/utils/bootPerf'

type Navigation = 'initial' | 'pop' | 'push' | 'replace'

export function startReactNavigation() {
  const container = document.getElementById('app')
  if (!container) throw new Error('缺少页面挂载点')
  const root = createRoot(container)
  const history = createBrowserHistory()
  const sessions = startMainSessions()
  const { account, permissions } = sessions
  let current: NativePage | undefined
  let committedGeneration = account.getGeneration()
  let entering = 0
  let pending = false
  let transferred = false
  let routeError = ''
  let startedAt = 0
  let token = account.getSnapshot().token

  const signedIn = () => Boolean(account.getSnapshot().token)
  const featureAccess = () => readFeatureAccess(permissions.getSnapshot())
  const getGate = (route: NativePage) => getAppGateState(route, { isAuthenticated: signedIn() }, featureAccess(), routeError)
  const verifyAccess = () => permissions.ensureVerified().catch(() => { /* The session supplies the error state. */ })
  const goBack = () => history.go(-1)
  const goToAccountEntry = () => navigate(signedIn() ? '/' : '/login', 'push')
  const renderMainFrame = createMainFrameRenderer({
    push: path => navigate(path, 'push'),
    replace: path => navigate(path, 'replace'),
    resolve: history.createHref,
  }, sessions, () => {})

  const authenticate: RootReactRouteServices['authenticate'] = async (mode, values) => {
    if (account.getSnapshot().loading) return '账号请求正在处理，请稍候'
    const from = current
    const { username, password, email, nickname, phone } = values
    const success = mode === 'login' ? await account.login(username, password)
      : await account.register(username, password, email, nickname, phone)
    if (!success) return account.getSnapshot().error || (mode === 'login' ? '登录失败' : '注册失败')
    if (current === from && !transferred) {
      const redirect = mode === 'login' ? from?.query.redirect : undefined
      navigate(authRedirectPath(redirect, window.location.origin), 'push')
    }
    return null
  }

  function render() {
    if (transferred) return
    // Permission revalidation may finish before the destination's lazy code.
    // Keep the old committed page inactive while navigating between accounts.
    const active = pending && committedGeneration !== account.getGeneration() ? undefined : current
    const state = active ? getGate(active) : routeError ? 'route-error' : 'loading'
    const rootPage = state === 'allowed' && active?.rootPage ? createElement(loadedReactRoute(active.rootPage), {
      key: String(active.name ?? active.path), isAuthenticated: signedIn(), goBack, goToAccountEntry,
      navigate: path => navigate(path, 'push'), authenticate,
    }) : null
    const access = featureAccess()
    root.render(createElement(AppGate, {
      state, isAuthenticated: signedIn(), routeError, startedAt,
      phase: active ? '正在确认页面访问权限。' : '正在准备页面。',
      detail: access.error ? (access.isVerificationPending ? '正在重试权限检查。' : access.error)
        : active ? `路由已匹配：${active.fullPath}`
        : current ? '正在加载目标页面。' : '首次打开时正在确认访问权限并加载页面。',
      rootPage,
      mainFrame: active && state === 'allowed' && !rootPage ? renderMainFrame(active, pending ? 'navigation' : null) : null,
      retryAccess: verifyAccess, reload: () => window.location.reload(), goBack, goToAccountEntry,
    }))
  }

  const stopAccess = permissions.subscribe(render)
  const stopAccount = account.subscribe(() => {
    const next = account.getSnapshot().token
    if (token !== next) {
      token = next
      if (current && getGate(current) === 'loading') void verifyAccess()
    }
    render()
  })
  const stopHistory = history.listen(path => navigate(path, 'pop'))

  function showRouteError(error: unknown, path: string, ticket: number) {
    if (ticket !== entering || transferred) return
    pending = false
    recoverRouteResource(error, path, message => { routeError = message })
    render()
  }

  function navigate(path: string, mode: Navigation) {
    void enter(path, mode)
  }

  async function enter(path: string, mode: Navigation) {
    if (transferred) return
    const requested = new URL(path, window.location.href)
    if (requested.origin !== window.location.origin) return
    const compatibility = followCompatibilityUrl(requested)
    const destination = findNativePage(compatibility.url)
    const url = destination ? compatibility.url : requested
    if (url !== requested && (mode !== 'push' || compatibility.replace)) mode = 'replace'
    const fullPath = url.pathname + url.search + url.hash
    const redirectMode = mode === 'push' ? 'push' : 'replace'
    if (destination && !signedIn() && (destination.meta.requiresAuth || destination.meta.requiresAdmin)) {
      return enter('/login', redirectMode)
    }
    if (signedIn() && (destination?.name === 'Login' || destination?.name === 'Register')) return enter('/', redirectMode)

    const ticket = ++entering
    if (current) startedAt = performance.now()
    routeError = ''
    pending = true
    render()
    try {
      if (!destination) {
        const { startLegacyNavigation } = await import('./startMainApp')
        if (ticket !== entering) return
        const target = (mode === 'push' || mode === 'replace') && fullPath !== history.location
          ? { path: fullPath, replace: mode === 'replace' } : undefined
        startLegacyNavigation(sessions, history, root, target)
        transferred = true
        stopHistory()
        stopAccount()
        stopAccess()
        return
      }

      const loader = destination.rootPage ? loadReactRoute(destination.rootPage)
        : destination.meta.reactRoute ? loadReactRoute(destination.meta.reactRoute) : Promise.resolve()
      await Promise.all([loader, getGate(destination) === 'loading' ? verifyAccess() : undefined])
      if (ticket !== entering) return

      if (mode === 'push' && fullPath !== history.location) history.push(fullPath)
      if (mode === 'replace' && fullPath !== history.location) history.replace(fullPath)
      if (!destination.rootPage && destination.query.contact === 'author' && getGate(destination) === 'allowed') {
        openAuthorContact()
        const { contact: _, ...query } = destination.query
        history.replace(compatibilityHref({ path: destination.path, query, hash: url.hash }))
      }
      finishRouteLoad(history.replace)
      current = findNativePage(new URL(history.location, window.location.origin)) ?? destination
      committedGeneration = account.getGeneration()
      pending = false
      const permissionKey = getMatchedPermissionKey(destination)
      const title = permissionKey ? buildPermissionTitleSegments(permissionKey, { omitRoot: true }).join('/') : ''
      document.title = title ? `${title} - CodeYun` : 'CodeYun'
      render()
    } catch (error) {
      showRouteError(error, fullPath, ticket)
    }
  }

  markBootPerf('main.before-mount')
  navigate(history.location, 'initial')
  markBootPerf('main.after-mount')
}
