import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  fetchEastmoneyAkshareHistory, fetchLatestEastmoneyMarketQuotes, syncEastmoneyCalculatorMarketQuotes,
  type EastmoneyCalculatorTarget, type EastmoneyMarketQuote,
} from '@/api/eastmoney'
import { targetKey, type Quote } from './calculatorModel'

const retryMs = 10_000

export function useCalculatorQuotes(targets: EastmoneyCalculatorTarget[]) {
  const [quotes, setQuotes] = useState<ReadonlyMap<string, Quote>>(() => new Map())
  const current = useRef(quotes)
  const items = useRef(targets)
  const lifecycle = useRef<AbortController | null>(null)
  const historical = useRef(new Map<string, AbortSignal>())
  useLayoutEffect(() => { items.current = targets }, [targets])

  const publish = useCallback((key: string, quote: Quote, signal: AbortSignal) => {
    if (signal.aborted) return
    const prior = current.current.get(key)
    if (prior && (quote.fetchedAt < prior.fetchedAt || (!quote.fetchedAt && quote.updateTime <= prior.updateTime))) return
    const next = new Map(current.current).set(key, quote)
    current.current = next
    setQuotes(next)
  }, [])

  const forTarget = useCallback(async (target: EastmoneyCalculatorTarget) => {
    const signal = lifecycle.current?.signal
    const key = targetKey(target)
    if (!signal || signal.aborted || current.current.has(key) || historical.current.has(key)) return
    historical.current.set(key, signal)
    const start = new Date()
    start.setDate(start.getDate() - 45)
    try {
      const history = await fetchEastmoneyAkshareHistory({
        ...target, period: 'daily', start_date: start.toISOString().slice(0, 10), refresh: false,
      }, signal)
      const last = history.items[history.items.length - 1]
      if (last?.close != null && Number.isFinite(last.close)) {
        publish(key, { price: last.close, updateTime: last.date, fetchedAt: 0 }, signal)
      }
    } catch {
      // A quote can still arrive in the next local market refresh.
    } finally {
      if (historical.current.get(key) === signal) historical.current.delete(key)
    }
  }, [publish])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    lifecycle.current = controller
    let timer: number | undefined
    let refreshing = false

    function accept(quote: EastmoneyMarketQuote) {
      if (quote.price == null || !Number.isFinite(quote.price)) return
      publish(targetKey(quote), { price: quote.price, updateTime: quote.update_time, fetchedAt: quote.fetched_at }, signal)
    }

    async function refresh() {
      if (signal.aborted || refreshing || document.hidden) return
      refreshing = true
      window.clearTimeout(timer)
      let delay = retryMs
      try {
        const result = await syncEastmoneyCalculatorMarketQuotes(signal)
        result.items.forEach(accept)
        const ttl = result.ttl_seconds * 1000
        const times = result.items.map(item => item.fetched_at).filter(value => Number.isFinite(value) && value > 0)
        if (Number.isFinite(ttl) && ttl > 0) {
          if (result.target_count === 0) delay = Math.max(1000, ttl)
          else if (times.length && result.error_count === 0) delay = Math.max(1000, Math.min(...times) * 1000 + ttl - Date.now())
        }
      } catch {
        // Keep the last quote and retry while the page remains active.
      } finally {
        refreshing = false
        if (!signal.aborted && !document.hidden) timer = window.setTimeout(() => void refresh(), delay)
      }
    }

    void (async () => {
      await refresh()
      if (signal.aborted) return
      try { (await fetchLatestEastmoneyMarketQuotes(signal)).items.forEach(accept) } catch { /* optional cache */ }
      if (!signal.aborted) await Promise.all(items.current.map(forTarget))
    })()
    function visibility() {
      if (document.hidden) window.clearTimeout(timer)
      else void refresh()
    }
    document.addEventListener('visibilitychange', visibility)
    return () => {
      controller.abort()
      lifecycle.current = null
      historical.current.clear()
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', visibility)
    }
  }, [forTarget, publish])

  return { quotes, forTarget }
}
