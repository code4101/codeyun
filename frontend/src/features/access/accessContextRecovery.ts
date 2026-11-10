/** Retry only the failed directory request; preserve the current page and editor state. */
export function startAccessContextRecovery(
  access: { needsRecovery: () => boolean; reload: () => Promise<unknown> },
  host = window,
) {
  let stopped = false
  let pending = false
  let delay = 1000
  let timer: number | undefined
  async function retry() {
    if (stopped || pending || !access.needsRecovery()) return
    pending = true
    try {
      await access.reload()
    } catch {
      // The store exposes the error; keep trying until recovery or unmount.
    } finally {
      pending = false
      if (!stopped && access.needsRecovery()) {
        timer = host.setTimeout(retry, delay)
        delay = Math.min(delay * 2, 30_000)
      }
    }
  }
  function resume() {
    if (host.document.visibilityState === 'hidden') return
    host.clearTimeout(timer)
    delay = 1000
    void retry()
  }
  host.addEventListener('online', resume)
  host.document.addEventListener('visibilitychange', resume)
  void retry()
  return () => {
    stopped = true
    host.clearTimeout(timer)
    host.removeEventListener('online', resume)
    host.document.removeEventListener('visibilitychange', resume)
  }
}
