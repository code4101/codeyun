import { useEffect, useRef, useState } from 'react'
import {
  fetchWeChatDbChats, fetchWeChatDbDevices, fetchWeChatDbMessageCount, fetchWeChatDbMessages,
  fetchWeChatDbMessageTypes, fetchWeChatDbStatus,
  type WeChatDbChat, type WeChatDbDevice, type WeChatDbMessage, type WeChatDbMessageType, type WeChatDbStatus,
} from '@/api/wechatArchive'
import { getErrorMessage } from './archiveDisplay'

type Report = (message: string) => void
const lastPage = (total: number, size: number) => Math.max(1, Math.ceil(total / size))

export function useArchiveDevices(qq: boolean, revision: number, report: Report) {
  const [devices, setDevices] = useState<WeChatDbDevice[]>([])
  const [selected, select] = useState('')
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    void fetchWeChatDbDevices(controller.signal).then(result => {
      if (controller.signal.aborted) return
      const items = result.items.filter(item => qq === (item.source_format === 'tim_legacy'))
      setDevices(items)
      select(previous => items.some(item => item.id === previous) ? previous
        : items.find(item => item.current)?.id || items.find(item => item.ready)?.id || items[0]?.id || '')
    }).catch(error => {
      if (!controller.signal.aborted) report(getErrorMessage(error))
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [qq, revision, report])
  return { devices, device: devices.find(item => item.id === selected), select, loading }
}

export function useArchiveStatus(device: string, revision: number, report: Report) {
  const [status, setStatus] = useState<WeChatDbStatus | null>(null)
  useEffect(() => {
    if (!device) return
    const { signal, abort } = createRequest()
    void fetchWeChatDbStatus({ device_id: device }, signal).then(payload => {
      if (!signal.aborted) setStatus(payload)
    }).catch(error => { if (!signal.aborted) report(getErrorMessage(error)) })
    return abort
  }, [device, revision, report])
  return status
}

function createRequest() {
  const controller = new AbortController()
  return { signal: controller.signal, abort: () => controller.abort() }
}

type ChatQuery = { device: string; revision: number; search: string; page: number; size: number; folded: boolean }

export function useArchiveChats({ device, revision, search, page, size, folded }: ChatQuery, report: Report) {
  const [result, setResult] = useState<{ items: WeChatDbChat[]; total: number; page: number }>({ items: [], total: 0, page: 1 })
  const [loading, setLoading] = useState(false)
  useEffect(() => {
    if (!device) return
    const { signal, abort } = createRequest()
    setLoading(true)
    const query = (index: number) => fetchWeChatDbChats({
      device_id: device, q: search || undefined, limit: size, offset: (index - 1) * size,
      scope: folded ? 'folded' : 'main',
    }, signal)
    async function load() {
      try {
        const initial = await query(page)
        if (signal.aborted) return
        const target = Math.min(page, lastPage(initial.total, size))
        const payload = page === target ? initial : await query(target)
        if (!signal.aborted) setResult({ ...payload, page: target })
      } catch (error) {
        if (!signal.aborted) report(getErrorMessage(error))
      } finally {
        if (!signal.aborted) setLoading(false)
      }
    }
    void load()
    return abort
  }, [device, revision, search, page, size, folded, report])
  return { ...result, loading }
}

export function useArchiveTypes(device: string, username: string, revision: number, report: Report) {
  const [types, setTypes] = useState<WeChatDbMessageType[]>([])
  useEffect(() => {
    setTypes([])
    if (!device || !username) return
    const { signal, abort } = createRequest()
    void fetchWeChatDbMessageTypes({ device_id: device, chat_username: username }, signal).then(payload => {
      if (!signal.aborted) setTypes(payload.items)
    }).catch(error => { if (!signal.aborted) report(getErrorMessage(error)) })
    return abort
  }, [device, username, revision, report])
  return types
}

type MessageQuery = {
  device: string; username: string; revision: number; qq: boolean
  search: string; type: string; page: number | null; size: number; initialCount: number | null
}

export function useArchiveMessages({ device, username, revision, qq, search, type, page, size, initialCount }: MessageQuery, report: Report) {
  const [result, setResult] = useState<{ items: WeChatDbMessage[]; total: number; page: number }>({ items: [], total: 0, page: 1 })
  const [loading, setLoading] = useState(false)
  const [resources, setResources] = useState<'idle' | 'loading' | 'slow'>('idle')
  const countCache = useRef<{ key: string; total: number } | null>(null)
  useEffect(() => {
    if (!device || !username) return
    const { signal, abort } = createRequest()
    let timer: number | undefined
    setLoading(true)
    setResources('idle')
    const filters = { device_id: device, chat_username: username, q: search || undefined, message_type: type || undefined }
    const countKey = JSON.stringify([filters, revision])
    const query = (index: number, total?: number, includeResources = false) => fetchWeChatDbMessages({
      ...filters, limit: size, offset: (index - 1) * size,
      order: 'asc', include_resources: includeResources, known_total: total || undefined,
    }, signal)
    async function hydrate(index: number, plain: WeChatDbMessage[], total: number) {
      setResources('loading')
      timer = window.setTimeout(() => { if (!signal.aborted) setResources('slow') }, 2500)
      try {
        const payload = await query(index, total, true)
        if (signal.aborted) return
        const byId = new Map(payload.items.map(message => [message.local_id, message]))
        setResult({ items: plain.map(message => byId.get(message.local_id) || message), total: payload.total, page: index })
      } catch (error) {
        if (!signal.aborted) report(`图片资源仍在本地同步/解析，可稍后刷新：${getErrorMessage(error)}`)
      } finally {
        window.clearTimeout(timer)
        if (!signal.aborted) setResources('idle')
      }
    }
    async function load() {
      try {
        const cached = countCache.current?.key === countKey ? countCache.current.total : undefined
        let total = cached
        if (page == null) {
          total = !search && !type && revision === 0 && initialCount != null
            ? initialCount : (await fetchWeChatDbMessageCount(filters, signal)).total
        }
        if (signal.aborted) return
        let target = page ?? lastPage(total ?? 0, size)
        let payload = await query(target, total)
        if (signal.aborted) return
        if (!payload.items.length && target > lastPage(payload.total, size)) {
          target = lastPage(payload.total, size)
          payload = await query(target, payload.total)
        }
        if (signal.aborted) return
        countCache.current = { key: countKey, total: payload.total }
        setResult({ ...payload, page: target })
        if (!qq && payload.items.length) void hydrate(target, payload.items, payload.total)
      } catch (error) {
        if (!signal.aborted) report(getErrorMessage(error))
      } finally {
        if (!signal.aborted) setLoading(false)
      }
    }
    void load()
    return () => { abort(); window.clearTimeout(timer) }
  }, [device, username, revision, qq, search, type, page, size, initialCount, report])
  return { ...result, loading, resources }
}
