const RETRY_STORAGE_KEY = 'codeyun_route_load_retry'
const RETRY_QUERY_KEY = '_route_retry'
const RETRY_MAX_AGE_MS = 60_000

function isResourceLoadError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error || '')
  return /failed to fetch dynamically imported module|error loading dynamically imported module|importing a module script failed|load failed/i.test(message)
}

function readLastRetryAt(): number {
  try {
    return Number(window.sessionStorage.getItem(RETRY_STORAGE_KEY) || 0)
  } catch {
    return 0
  }
}

function rememberRetry(now: number) {
  try {
    window.sessionStorage.setItem(RETRY_STORAGE_KEY, String(now))
  } catch {
    // sessionStorage may be unavailable in private or restricted browser contexts.
  }
}

function clearRememberedRetry() {
  try {
    window.sessionStorage.removeItem(RETRY_STORAGE_KEY)
  } catch {
    // sessionStorage may be unavailable in private or restricted browser contexts.
  }
}

function reloadWithCacheBuster(now: number, targetPath?: string) {
  // 导航失败时地址栏仍是上一页，重试必须进入用户本次选择的目标。
  const url = new URL(targetPath || window.location.href, window.location.href)
  url.searchParams.set(RETRY_QUERY_KEY, String(now))
  window.location.replace(url.toString())
}

function clearRetryQueryParam(replace: (path: string) => void) {
  const url = new URL(window.location.href)
  if (!url.searchParams.has(RETRY_QUERY_KEY)) return
  url.searchParams.delete(RETRY_QUERY_KEY)
  replace(`${url.pathname}${url.search}${url.hash}`)
}

export function recoverRouteResource(error: unknown, targetPath: string, onError: (message: string) => void) {
  if (!isResourceLoadError(error)) {
    onError(error instanceof Error ? error.message : String(error || '页面启动失败'))
    return
  }

  const now = Date.now()
  if (now - readLastRetryAt() > RETRY_MAX_AGE_MS) {
    rememberRetry(now)
    reloadWithCacheBuster(now, targetPath)
    return
  }

  onError('页面资源加载失败，请重新加载。')
}

export function finishRouteLoad(replace = (path: string) => window.history.replaceState(window.history.state, '', path)) {
  clearRememberedRetry()
  clearRetryQueryParam(replace)
}
