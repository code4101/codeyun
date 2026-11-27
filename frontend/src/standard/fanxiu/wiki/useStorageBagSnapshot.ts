import { useCallback, useEffect, useRef, useState } from 'react'
import {
  deleteFanxiuStorageBagAtlasItem, getFanxiuBusinessStorageBag, setFanxiuStorageBagAutoClaim,
  setFanxiuStorageBagNote, syncFanxiuBusinessStorageBag, type FanxiuStorageBagItem,
  type FanxiuStorageBagResponse, type FanxiuStorageBagSnapshot,
} from '@/api/fanxiu/storageBag'
import type { AccountSession } from '@/features/account/accountSession'
import { rankingError } from '../schedule/rankingError'
import { storageBagItemId, storageBagItemName } from './storageBagPresentation'

type Notice = { tone: 'success' | 'warning' | 'error'; message: string; read?: boolean }
type Scope = { generation: number; read: AbortController | null; writes: Set<string>; denied: boolean; readDenied: boolean }
const emptyRows: FanxiuStorageBagItem[] = []

function statusCode(error: unknown) {
  return (error as { response?: { status?: number } })?.response?.status
}

export function storageBagRows(bag: FanxiuStorageBagSnapshot | null) {
  if (Array.isArray(bag?.items)) return bag.items
  return Array.isArray(bag?.notable_items) ? bag.notable_items : emptyRows
}

export function useStorageBagSnapshot(account: AccountSession) {
  const [response, setResponse] = useState<FanxiuStorageBagResponse>()
  const [loading, setLoading] = useState(true)
  const [writeDenied, setWriteDenied] = useState(false)
  const [readDenied, setReadDenied] = useState(false)
  const [pending, setPending] = useState<ReadonlySet<string>>(new Set())
  const [notice, setNotice] = useState<Notice>()
  const scopeRef = useRef<Scope | null>(null)
  const isCurrent = useCallback((scope: Scope) => scopeRef.current === scope && account.getGeneration() === scope.generation, [account])

  useEffect(() => {
    if (!account.getSnapshot().token) {
      setReadDenied(true)
      setLoading(false)
      setNotice({ tone: 'error', read: true, message: '请登录后查看储物袋' })
      return
    }
    const scope: Scope = { generation: account.getGeneration(), read: null, writes: new Set(), denied: false, readDenied: false }
    scopeRef.current = scope
    async function read(initial: boolean) {
      if (!isCurrent(scope) || scope.read || scope.writes.size) return
      const controller = new AbortController()
      scope.read = controller
      const current = () => isCurrent(scope) && !controller.signal.aborted
      try {
        const next = await getFanxiuBusinessStorageBag(controller.signal)
        if (!current()) return
        setResponse(next)
        scope.readDenied = false
        setReadDenied(false)
        setNotice(previous => previous?.read ? undefined : previous)
      } catch (error) {
        if (!current()) return
        const status = statusCode(error)
        if (status === 401 || status === 403) {
          scope.readDenied = true
          setReadDenied(true)
          setResponse(undefined)
        }
        if (initial || scope.readDenied) setNotice({ tone: 'error', read: true, message: rankingError(error, '读取储物袋快照失败') })
      } finally {
        if (current()) {
          scope.read = null
          setLoading(false)
        }
      }
    }
    void read(true)
    const timer = window.setInterval(() => { void read(false) }, 15_000)
    return () => {
      scope.read?.abort()
      scopeRef.current = null
      window.clearInterval(timer)
    }
  }, [account, isCurrent])

  const candidate = response?.bag
  const bag = candidate?.source === 'storage_bag_runtime_atlas' && candidate.complete === true ? candidate : null

  function patchRow(baseId: number, patch: Partial<FanxiuStorageBagItem>) {
    setResponse(previous => {
      if (!previous?.bag) return previous
      const items = storageBagRows(previous.bag).map(row => Number(storageBagItemId(row)) === baseId ? { ...row, ...patch } : row)
      return { ...previous, bag: { ...previous.bag, items } }
    })
  }

  async function write(key: string, fallback: string, action: (current: () => boolean) => Promise<void>) {
    const scope = scopeRef.current
    if (!scope || !isCurrent(scope) || scope.denied || scope.readDenied || loading || scope.writes.has(key) || scope.writes.has('sync')) return
    if (key === 'sync' && scope.writes.size) return
    const [kind, id] = key.split(':')
    if (id && scope.writes.has(`delete:${id}`)) return
    if (kind === 'delete' && (scope.writes.has(`note:${id}`) || scope.writes.has(`claim:${id}`))) return
    scope.read?.abort()
    scope.read = null
    scope.writes.add(key)
    const current = () => isCurrent(scope)
    setPending(new Set(scope.writes))
    setNotice(undefined)
    try {
      await action(current)
    } catch (error) {
      if (current()) {
        scope.denied ||= statusCode(error) === 403
        setWriteDenied(scope.denied)
        if (statusCode(error) === 401) {
          scope.readDenied = true
          setReadDenied(true)
          setResponse(undefined)
        }
        setNotice({ tone: 'error', message: rankingError(error, fallback) })
      }
    } finally {
      scope.writes.delete(key)
      if (current()) setPending(new Set(scope.writes))
    }
  }

  function sync() {
    return write('sync', '储物袋同步失败', async current => {
      const next = await syncFanxiuBusinessStorageBag()
      if (!current()) return
      setResponse(previous => next.ok || next.bag ? next : { ...next, bag: previous?.bag })
      setNotice(next.ok
        ? { tone: 'success', message: '储物袋已从游戏显式同步' }
        : { tone: 'warning', message: next.reason || '储物袋 Runtime 当前不可用，已保留上次缓存' })
    })
  }

  function updateClaim(row: FanxiuStorageBagItem, next: boolean) {
    const id = Number(storageBagItemId(row))
    if (!Number.isInteger(id) || id <= 0) return
    return write(`claim:${id}`, '保存自动领取状态失败', async current => {
      patchRow(id, { auto_claim: next })
      try {
        const result = await setFanxiuStorageBagAutoClaim(id, next)
        if (current()) patchRow(id, { auto_claim: result.auto_claim })
      } catch (error) {
        if (current()) patchRow(id, { auto_claim: row.auto_claim })
        throw error
      }
    })
  }

  function updateNote(row: FanxiuStorageBagItem, text: string) {
    const id = Number(storageBagItemId(row))
    const next = text.trim()
    if (!Number.isInteger(id) || id <= 0 || next === (row.note ?? '')) return
    return write(`note:${id}`, '保存备注失败', async current => {
      patchRow(id, { note: next })
      try {
        const result = await setFanxiuStorageBagNote(id, next)
        if (current()) patchRow(id, { note: result.note })
      } catch (error) {
        if (current()) patchRow(id, { note: row.note })
        throw error
      }
    })
  }

  function remove(row: FanxiuStorageBagItem) {
    const id = Number(storageBagItemId(row))
    const currentRow = storageBagRows(bag).find(item => Number(storageBagItemId(item)) === id)
    if (!currentRow || !Number.isInteger(id) || id <= 0 || Number(currentRow.num || 0) !== 0) return
    return write(`delete:${id}`, '删除图鉴条目失败', async current => {
      const result = await deleteFanxiuStorageBagAtlasItem(id)
      if (!current()) return
      setResponse(previous => {
        if (!previous?.bag) return previous
        const items = storageBagRows(previous.bag).filter(item => Number(storageBagItemId(item)) !== id)
        return { ...previous, bag: { ...previous.bag, items, atlas_count: result.atlas_count,
          zero_count: Math.max(0, Number(previous.bag.zero_count || 0) - 1) } }
      })
      setNotice({ tone: 'success', message: `已从图鉴删除「${storageBagItemName(row)}」` })
    })
  }

  return { bag, state: response?.state || (response?.ok ? 'complete' : response ? 'runtime_unavailable' : ''),
    reason: response?.reason, pending, loading, writeDenied, readDenied, notice, sync, updateClaim, updateNote, remove }
}
