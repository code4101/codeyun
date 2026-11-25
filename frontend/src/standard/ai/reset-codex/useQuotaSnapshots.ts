import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  fetchCodexQuota, fetchDeepSeekBalance, fetchOpenAiApiCredits, fetchOpenCodeUsage, fetchOriginCoderBalance,
  refreshCodexQuota, refreshDeepSeekBalance, refreshOpenCodeUsage,
  type CodexQuotaResponse, type DeepSeekBalanceResponse, type OpenAiApiCredits,
  type OpenCodeUsageResponse, type OriginCoderBalance,
} from '@/api/codexSetup'

interface Quotas {
  codex: CodexQuotaResponse
  openai: OpenAiApiCredits
  origin: OriginCoderBalance
  opencode: OpenCodeUsageResponse
  deepseek: DeepSeekBalanceResponse
}

type Snapshots = { [K in keyof Quotas]?: { value?: Quotas[K]; error: string } }
const pollMs = 60_000

export function useQuotaSnapshots() {
  const [snapshots, setSnapshots] = useState<Snapshots>({})
  const [refreshing, setRefreshing] = useState(false)
  const active = useRef<{ controller: AbortController; manual: boolean } | null>(null)

  const collect = useCallback(async (manual: boolean) => {
    if (active.current && (!manual || active.current.manual)) return
    active.current?.controller.abort()
    const controller = new AbortController()
    const { signal } = controller
    active.current = { controller, manual }
    if (manual) setRefreshing(true)

    async function read<K extends keyof Quotas>(key: K, request: () => Promise<Quotas[K]>) {
      try {
        const value = await request()
        if (!signal.aborted) setSnapshots(current => ({ ...current, [key]: { value, error: '' } }))
      } catch (failure) {
        if (!signal.aborted) setSnapshots(current => ({
          ...current, [key]: { value: current[key]?.value, error: errorMessage(failure) },
        }))
      }
    }

    try {
      await Promise.all([
        read('codex', () => (manual ? refreshCodexQuota : fetchCodexQuota)(signal)),
        read('openai', () => fetchOpenAiApiCredits(manual, signal)),
        read('origin', () => fetchOriginCoderBalance(manual, signal)),
        read('opencode', () => (manual ? refreshOpenCodeUsage : fetchOpenCodeUsage)(signal)),
        read('deepseek', () => (manual ? refreshDeepSeekBalance : fetchDeepSeekBalance)(signal)),
      ])
    } finally {
      if (active.current?.controller === controller) {
        active.current = null
        if (manual) setRefreshing(false)
      }
    }
  }, [])

  useEffect(() => {
    void collect(false)
    // An open page re-reads cached snapshots. Only a manual refresh gathers live balances.
    const timer = window.setInterval(() => void collect(false), pollMs)
    return () => {
      window.clearInterval(timer)
      active.current?.controller.abort()
      active.current = null
    }
  }, [collect])

  return { snapshots, refreshing, refresh: () => void collect(true) }
}
