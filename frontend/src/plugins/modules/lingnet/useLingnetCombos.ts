import { useCallback, useEffect, useRef, useState } from 'react'
import type { CombosView } from '@lingnet/combosApi'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'

export type SaveCombo = (action: (current: CombosView) => Promise<string | void>) => Promise<CombosView | undefined>

export function useLingnetCombos(api: LingnetHostApi, signal: AbortSignal) {
  const current = useRef<CombosView | undefined>(undefined)
  const revision = useRef(0)
  const lock = useRef(false)
  const [view, setView] = useState<CombosView>()
  const [pending, setPending] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const reload = useCallback(async () => {
    const id = ++revision.current
    if (signal.aborted) return
    setLoading(true)
    try {
      const snapshot = await api.combos()
      if (signal.aborted || revision.current !== id) return
      current.current = snapshot
      setView(snapshot)
      return snapshot
    } catch (error) {
      if (!signal.aborted && revision.current === id) setError(errorMessage(error))
    } finally {
      if (!signal.aborted && revision.current === id) setLoading(false)
    }
  }, [api, signal])

  useEffect(() => {
    let live = true
    void reload().then(async result => {
      if (!live || !result?.editable || signal.aborted) return
      await api.refreshCatalogs()
      if (live && !signal.aborted && !lock.current) await reload()
    }).catch(() => {})
    return () => { live = false; revision.current++ }
  }, [api, reload, signal])

  const save: SaveCombo = useCallback(async action => {
    const snapshot = current.current
    if (!snapshot || signal.aborted || lock.current) return
    lock.current = true
    ++revision.current
    setPending(true)
    setError('')
    setNotice('')
    try {
      const message = await action(snapshot)
      if (signal.aborted) return
      if (message) setNotice(message)
      await reload()
      return current.current
    } catch (error) {
      if (!signal.aborted) {
        setError(errorMessage(error))
        // An action can write to the resource host before a later request fails.
        await reload()
      }
    } finally {
      lock.current = false
      if (!signal.aborted) setPending(false)
    }
  }, [reload, signal])

  function retry() {
    setError('')
    void reload()
  }

  return { view, loading, pending, error, notice, save, retry, report: setNotice, fail: setError }
}
