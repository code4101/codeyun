import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  fetchCodexQuota, fetchDeepSeekBalance, fetchHahaModelUsage, fetchOpenAiApiCredits, fetchOpenCodeUsageAccounts, fetchOriginCoderBalance,
  type CodexQuotaResponse, type DeepSeekBalanceResponse, type HahaModelUsageResponse, type OpenAiApiCredits,
  type OpenCodeUsageAccountsResponse, type OriginCoderBalance,
} from '@/api/codexSetup'

interface Quotas {
  codex: CodexQuotaResponse
  openai: OpenAiApiCredits
  origin: OriginCoderBalance
  opencode: OpenCodeUsageAccountsResponse
  deepseek: DeepSeekBalanceResponse
  hahamodel: HahaModelUsageResponse
}

type Snapshots = { [K in keyof Quotas]?: { value?: Quotas[K]; error: string } }
const pollMs = 60_000

export function useQuotaSnapshots() {
  const [snapshots, setSnapshots] = useState<Snapshots>({})
  const active = useRef<AbortController | null>(null)

  const collect = useCallback(async () => {
    active.current?.abort()
    const controller = new AbortController()
    const { signal } = controller
    active.current = controller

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
        read('codex', () => fetchCodexQuota(signal)),
        read('openai', () => fetchOpenAiApiCredits(false, signal)),
        read('origin', () => fetchOriginCoderBalance(false, signal)),
        read('opencode', () => fetchOpenCodeUsageAccounts(signal)),
        read('deepseek', () => fetchDeepSeekBalance(signal)),
        read('hahamodel', () => fetchHahaModelUsage(signal)),
      ])
    } finally {
      if (active.current === controller) active.current = null
    }
  }, [])

  useEffect(() => {
    void collect()
    // An open page re-reads cached snapshots; background jobs gather live balances.
    const timer = window.setInterval(() => void collect(), pollMs)
    return () => {
      window.clearInterval(timer)
      active.current?.abort()
      active.current = null
    }
  }, [collect])

  return { snapshots }
}
