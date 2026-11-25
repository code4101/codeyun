import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'

/** Serialize actions in one view and drop their results when the view unmounts. */
export function useCatalogAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const pending = useRef<AbortController | null>(null)
  useLayoutEffect(() => () => {
    const controller = pending.current
    pending.current = null
    controller?.abort()
  }, [])

  const run = useCallback(async (action: (signal: AbortSignal) => Promise<string | void>) => {
    if (pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const message = await action(controller.signal)
      if (!controller.signal.aborted && message) setNotice(message)
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure))
    } finally {
      if (pending.current === controller) pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }, [])

  const dismiss = useCallback(() => { setError(''); setNotice('') }, [])
  return { run, busy, error, notice, dismiss }
}
