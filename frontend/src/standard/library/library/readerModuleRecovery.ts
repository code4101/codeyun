const RELOAD_KEY = 'codeyun:reader-module-reload'
const RELOAD_COOLDOWN_MS = 5 * 60 * 1000

export function isReaderModuleLoadError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : String(error ?? '')
  return /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS|Loading (?:CSS )?chunk [\w-]+ failed/i.test(message)
}

type RecoveryBrowser = {
  sessionStorage: Pick<Storage, 'getItem' | 'setItem'>
  location: Pick<Location, 'reload'>
}

/** 重新加载页面以重置失败的模块缓存并取得当前入口；冷却期跨刷新保留，避免刷新循环。 */
export function recoverReaderModuleLoad(error: unknown, browser: RecoveryBrowser = window): boolean {
  if (!isReaderModuleLoadError(error)) return false
  try {
    const now = Date.now()
    const previous = Number(browser.sessionStorage.getItem(RELOAD_KEY))
    if (previous > 0 && now - previous < RELOAD_COOLDOWN_MS) return false
    browser.sessionStorage.setItem(RELOAD_KEY, String(now))
    browser.location.reload()
    return true
  } catch {
    // 存储被禁用时保留人工重试，不能失去跨刷新防循环保护。
    return false
  }
}
