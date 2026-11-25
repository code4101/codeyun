import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchLatestEastmoneyMarketQuotes, refreshEastmoneyMarketQuotes, type EastmoneyMarketQuote } from '@/api/eastmoney'
import { errorMessage } from '@/api/httpErrors'
import { getBatchQuoteSourceLabel, isMarketQuoteSource, type BatchProfileModel } from './batchProfileModel'

export function useSyncQuotes() {
  const [quotes, setQuotes] = useState<EastmoneyMarketQuote[]>([])
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')
  const active = useRef<AbortController | null>(null)
  const revision = useRef(0)

  const refresh = useCallback(async () => {
    if (document.hidden || active.current) return
    const controller = new AbortController()
    revision.current += 1
    active.current = controller
    setRefreshing(true)
    try {
      const result = await refreshEastmoneyMarketQuotes(controller.signal)
      if (!controller.signal.aborted) {
        setQuotes(result.items)
        setError(result.error || '')
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure))
    } finally {
      if (active.current === controller) {
        active.current = null
        setRefreshing(false)
      }
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const requestedAt = revision.current
    const cacheIsCurrent = () => !controller.signal.aborted && revision.current === requestedAt
    void fetchLatestEastmoneyMarketQuotes(controller.signal).then(result => {
      if (cacheIsCurrent()) setQuotes(result.items)
    }).catch(() => {}).finally(() => { if (cacheIsCurrent()) void refresh() })
    const onVisible = () => { void refresh() }
    document.addEventListener('visibilitychange', onVisible)
    const timer = window.setInterval(onVisible, 60_000)
    return () => {
      controller.abort()
      active.current?.abort()
      active.current = null
      document.removeEventListener('visibilitychange', onVisible)
      window.clearInterval(timer)
    }
  }, [refresh])

  return { quotes, refreshing, error, refresh }
}

export function quoteStatus(profile: BatchProfileModel | null, refreshing: boolean, error: string) {
  if (!profile) return ''
  if (isMarketQuoteSource(profile.currentPriceSource)) {
    const label = [getBatchQuoteSourceLabel(profile.currentPriceSource), profile.currentPriceUpdatedAt].filter(Boolean).join(' ')
    return refreshing ? `${label}，刷新中` : label
  }
  if (profile.currentPriceSource === 'position') {
    const time = profile.currentPriceUpdatedAt ? ` ${profile.currentPriceUpdatedAt}` : ''
    if (error) return `行情未刷新，当前为快照价${time}`
    return refreshing ? `快照价${time}，尝试刷新` : `快照价${time}`
  }
  if (error) return '行情未连接'
  return refreshing ? '行情刷新中' : ''
}
