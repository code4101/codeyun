import { useEffect, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  fetchCodexQuota, fetchDeepSeekBalance, fetchHahaModelUsage, fetchOpenAiApiCredits, fetchOpenCodeUsageAccounts,
  fetchOriginCoderBalance, fetchQuotaRevisions,
  type CodexQuotaResponse, type DeepSeekBalanceResponse, type HahaModelUsageResponse, type OpenAiApiCredits,
  type OpenCodeUsageAccountsResponse, type OriginCoderBalance, type QuotaRevisions,
} from '@/api/codexSetup'
import {
  changedQuotaProviders, nextQuotaSnapshot, quotaProviderKeys,
  type QuotaProviderKey, type QuotaSnapshotEntry,
} from './quotaSnapshots'

interface Quotas {
  codex: CodexQuotaResponse
  openai: OpenAiApiCredits
  origin: OriginCoderBalance
  opencode: OpenCodeUsageAccountsResponse
  deepseek: DeepSeekBalanceResponse
  hahamodel: HahaModelUsageResponse
}

type Snapshots = { [K in keyof Quotas]?: QuotaSnapshotEntry<Quotas[K]> }
const pollMs = 60_000
const quotaReaders: { [K in keyof Quotas]: (signal: AbortSignal) => Promise<Quotas[K]> } = {
  codex: signal => fetchCodexQuota(signal, true),
  openai: signal => fetchOpenAiApiCredits(false, signal),
  origin: signal => fetchOriginCoderBalance(false, signal),
  opencode: signal => fetchOpenCodeUsageAccounts(signal, true),
  deepseek: signal => fetchDeepSeekBalance(signal),
  hahamodel: signal => fetchHahaModelUsage(signal, true),
}

export function useQuotaSnapshots() {
  const [snapshots, setSnapshots] = useState<Snapshots>({})

  useEffect(() => {
    let stopped = false
    let active: AbortController | null = null
    let timer: number | undefined
    let completedAt = 0
    let initialized = false
    const latest: Snapshots = {}
    const revisions: Partial<Record<QuotaProviderKey, string>> = {}

    function clearTimer() {
      if (timer === undefined) return
      window.clearTimeout(timer)
      timer = undefined
    }

    function schedule() {
      clearTimer()
      if (stopped || document.hidden) return
      const delay = completedAt ? Math.max(0, pollMs - (Date.now() - completedAt)) : 0
      timer = window.setTimeout(() => {
        timer = undefined
        void collect()
      }, delay)
    }

    async function collect() {
      if (stopped || active) return
      clearTimer()
      const controller = new AbortController()
      active = controller
      const { signal } = controller
      const successful = new Set<QuotaProviderKey>()

      function publish<K extends keyof Quotas>(key: K, value: Quotas[K] | undefined, error: string) {
        if (stopped || signal.aborted) return
        const next = nextQuotaSnapshot(latest[key], value, error)
        if (!next) return
        Object.assign(latest, { [key]: next })
        setSnapshots({ ...latest })
      }

      async function read<K extends QuotaProviderKey>(key: K) {
        try {
          const value = await quotaReaders[key](signal)
          if (stopped || signal.aborted) return false
          successful.add(key)
          publish(key, value, '')
          return true
        } catch (failure) {
          if (!stopped && !signal.aborted) publish(key, latest[key]?.value, errorMessage(failure))
          return false
        }
      }

      try {
        if (!initialized) {
          const [revisionResult] = await Promise.allSettled([
            fetchQuotaRevisions(signal),
            Promise.all(quotaProviderKeys.map(key => read(key))),
          ])
          if (revisionResult.status === 'fulfilled') {
            for (const key of successful) revisions[key] = revisionResult.value[key]
          }
          initialized = true
          return
        }
        const nextRevisions: QuotaRevisions = await fetchQuotaRevisions(signal)
        if (signal.aborted) return
        const changed = changedQuotaProviders(quotaProviderKeys, revisions, nextRevisions)
        if (!changed.length) return
        await Promise.all(changed.map(async key => {
          if (await read(key)) revisions[key] = nextRevisions[key]
        }))
      } catch {
        // Revision checks are best-effort; keep the current panels and retry next cycle.
      } finally {
        if (active === controller) {
          active = null
          completedAt = Date.now()
          schedule()
        }
      }
    }

    function resume() {
      if (stopped) return
      if (document.hidden) {
        clearTimer()
        return
      }
      if (!active) schedule()
    }

    if (document.hidden) schedule()
    else void collect()
    document.addEventListener('visibilitychange', resume)
    return () => {
      stopped = true
      clearTimer()
      document.removeEventListener('visibilitychange', resume)
      active?.abort()
      active = null
    }
  }, [])

  return { snapshots }
}
