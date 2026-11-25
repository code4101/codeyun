import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { listWechatBots, wechatTransportWarning, type WechatBotList } from '@/api/wechatBots'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'

const groupKey = 'codeyun.wechat-bots.collapsed-groups'

function readCollapsed() {
  try {
    const entries: unknown = JSON.parse(localStorage.getItem(groupKey) || '[]')
    return new Set(Array.isArray(entries) ? entries.filter((group): group is string => typeof group === 'string') : [])
  } catch {
    return new Set<string>()
  }
}

export function useCollapsedGroups() {
  const [collapsed, set] = useState(readCollapsed)
  useEffect(() => {
    try { localStorage.setItem(groupKey, JSON.stringify([...collapsed])) } catch { /* optional browser preference */ }
  }, [collapsed])
  return {
    collapsed,
    toggle: (group: string) => set(current => {
      const next = new Set(current)
      if (next.has(group)) next.delete(group)
      else next.add(group)
      return next
    }),
    rename: (before: string, after?: string) => set(current => {
      const next = new Set(current)
      if (next.delete(before) && after !== undefined) next.add(after)
      return next
    }),
  }
}

export function useBotSettings(table: RefObject<HTMLElement | null>) {
  const [data, setData] = useState<WechatBotList | null>(null)
  const [loadError, setLoadError] = useState('')
  const [transport, setTransport] = useState('')
  const request = useRef<AbortController | null>(null)
  const activity = useRef<'drag' | 'write' | null>(null)
  const action = useCatalogAction()

  const reload = useCallback(async () => {
    request.current?.abort()
    const controller = new AbortController()
    const { signal } = controller
    request.current = controller
    const list = listWechatBots(signal).then(result => {
      if (signal.aborted) return
      setData(result)
      setLoadError('')
    }).catch(error => {
      if (!signal.aborted) setLoadError(errorMessage(error))
    })
    const status = wechatTransportWarning(signal)
      .catch(() => '实时收发状态暂不可读取。')
      .then(message => { if (!signal.aborted) setTransport(message) })
    await Promise.all([list, status])
    if (request.current === controller) request.current = null
  }, [])

  useEffect(() => {
    const poll = () => {
      if (document.visibilityState === 'visible' && !request.current && !activity.current &&
        !table.current?.contains(document.activeElement)) void reload()
    }
    void reload()
    document.addEventListener('visibilitychange', poll)
    const timer = window.setInterval(poll, 5000)
    return () => {
      document.removeEventListener('visibilitychange', poll)
      window.clearInterval(timer)
      request.current?.abort()
      request.current = null
    }
  }, [reload, table])

  function setDragging(dragging: boolean) {
    if (dragging) {
      activity.current = 'drag'
      request.current?.abort()
    } else if (activity.current === 'drag') {
      activity.current = null
    }
  }

  function write(work: (signal: AbortSignal) => Promise<string | void>) {
    if (activity.current) return
    return action.run(async signal => {
      activity.current = 'write'
      request.current?.abort()
      try {
        return await work(signal)
      } finally {
        // A batch may have partially applied. Reconcile with the server before enabling edits.
        if (!signal.aborted) await reload()
        activity.current = null
      }
    })
  }

  return { data, loadError, transport, action, reload, setDragging, write }
}
