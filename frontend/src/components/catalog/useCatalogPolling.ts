import { useCallback, useEffect, useRef, useState } from 'react'

/** Schedule a single in-flight read, with cancellation on input changes and unmount. */
export function useCatalogPolling(read: (signal: AbortSignal) => Promise<void>, intervalMs: number) {
  const [loading, setLoading] = useState(true)
  const active = useRef<AbortController | null>(null)

  const refresh = useCallback(async () => {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setLoading(true)
    try {
      await read(controller.signal)
    } finally {
      if (active.current === controller) {
        active.current = null
        setLoading(false)
      }
    }
  }, [read])

  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => { if (!document.hidden) void refresh() }, intervalMs)
    return () => {
      window.clearInterval(timer)
      active.current?.abort()
      active.current = null
    }
  }, [refresh, intervalMs])

  return { loading, refresh }
}
