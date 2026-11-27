import { useCallback, useEffect, useRef, useState } from 'react'
import { getFanxiuMailRecords, syncFanxiuMailRuntime, type FanxiuMailRecord } from '@/api/fanxiu/mail'
import { getFanxiuItemCardsByIds } from '@/api/fanxiu/items'
import type { AccountSession } from '@/features/account/accountSession'
import { rankingError } from '../schedule/rankingError'
import type { RewardCards } from './mailPresentation'

function deniedByServer(error: unknown) {
  const status = (error as { response?: { status?: number } })?.response?.status
  return status === 401 || status === 403
}

export function useWikiMailSnapshot(account: AccountSession) {
  const [records, setRecords] = useState<FanxiuMailRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [syncing, setSyncing] = useState(false)
  const [permissionDenied, setPermissionDenied] = useState(false)
  const [notice, setNotice] = useState<{ message: string; error: boolean; source: 'read' | 'sync' }>()
  const lifetime = useRef<{ generation: number; read: AbortController | null; syncing: boolean } | null>(null)
  const reload = useCallback(async (mode: 'initial' | 'poll' | 'sync') => {
    const scope = lifetime.current
    if (!scope || (mode === 'poll' && (scope.read || scope.syncing))) return false
    scope.read?.abort()
    const controller = new AbortController()
    scope.read = controller
    const current = () => lifetime.current === scope && scope.generation === account.getGeneration() && !controller.signal.aborted
    try {
      const result = await getFanxiuMailRecords({ limit: 5000, source: 'runtime_memory', include_absent: true }, controller.signal)
      if (!current()) return false
      setRecords(result.records ?? [])
      setPermissionDenied(false)
      setNotice(previous => previous?.source === 'read' ? undefined : previous)
      return true
    } catch (error) {
      if (!current()) return false
      const denied = deniedByServer(error)
      if (denied) {
        setPermissionDenied(true)
        setRecords([])
      }
      if (denied || mode !== 'poll') setNotice({ source: 'read', error: true, message: rankingError(error, '读取邮件记录失败') })
      return false
    } finally {
      if (current()) {
        scope.read = null
        setLoading(false)
      }
    }
  }, [account])

  useEffect(() => {
    if (!account.getSnapshot().token) {
      setLoading(false)
      setPermissionDenied(true)
      setNotice({ source: 'read', error: true, message: '请登录后查看邮件记录' })
      return
    }
    const scope = { generation: account.getGeneration(), read: null, syncing: false }
    lifetime.current = scope
    void reload('initial')
    const interval = window.setInterval(() => { void reload('poll') }, 15_000)
    return () => {
      lifetime.current?.read?.abort()
      lifetime.current = null
      window.clearInterval(interval)
    }
  }, [account, reload])

  async function sync() {
    const scope = lifetime.current
    if (!scope || scope.syncing || permissionDenied || loading) return
    const current = () => lifetime.current === scope && scope.generation === account.getGeneration()
    scope.syncing = true
    setSyncing(true)
    setNotice(undefined)
    try {
      const result = await syncFanxiuMailRuntime()
      if (!current()) return
      if (await reload('sync') && current()) {
        setNotice({ source: 'sync', error: false, message: `已从游戏模型更新 ${result.record_count} 封邮件` })
      }
    } catch (error) {
      if (current()) {
        const denied = deniedByServer(error)
        if (denied) {
          scope.read?.abort()
          scope.read = null
          setPermissionDenied(true)
          setRecords([])
        }
        setNotice({ source: denied ? 'read' : 'sync', error: true, message: rankingError(error, '邮件动态快照更新失败') })
      }
    } finally {
      scope.syncing = false
      if (current()) setSyncing(false)
    }
  }

  return { records, loading, syncing, permissionDenied, notice, sync }
}

export function useMailRewardCards(account: AccountSession) {
  const [cards, setCards] = useState<RewardCards>({})
  const pending = useRef(new Set<string>())
  const read = useRef(new Set<AbortController>())
  useEffect(() => () => {
    for (const controller of read.current) controller.abort()
    read.current.clear()
    pending.current.clear()
  }, [account])
  const load = useCallback((ids: string[]) => {
    const missing = [...new Set(ids)].filter(id => !(id in cards) && !pending.current.has(id)).slice(0, 120)
    if (!missing.length) return
    const controller = new AbortController()
    read.current.add(controller)
    missing.forEach(id => pending.current.add(id))
    const generation = account.getGeneration()
    const current = () => !controller.signal.aborted && account.getGeneration() === generation
    void (async () => {
      const next: RewardCards = Object.fromEntries(missing.map(id => [id, null]))
      try {
        const response = await getFanxiuItemCardsByIds(missing, controller.signal)
        for (const card of response.cards ?? []) next[String(card.id)] = card
      } catch {
        // Keep the attachment and its original identity when enrichment fails.
      } finally {
        read.current.delete(controller)
        if (current()) {
          missing.forEach(id => pending.current.delete(id))
          setCards(previous => ({ ...previous, ...next }))
        }
      }
    })()
  }, [account, cards])
  return { cards, load }
}
