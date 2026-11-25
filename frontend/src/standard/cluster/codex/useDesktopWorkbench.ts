import { useCallback, useEffect, useRef, useState } from 'react'
import api from '@/api'
import type { AccountSession } from '@/features/account/accountSession'
import { desktopError, mergeDesktopDetail, type DesktopChat, type DesktopDetail, type DesktopProject } from './desktopWorkbenchModel'

const threadsPath = '/codex/desktop/threads'

function threadPath(id: string) { return `${threadsPath}/${encodeURIComponent(id)}` }

interface DesktopScope {
  signal: AbortSignal
  active: () => boolean
  reads: Map<string, Promise<void>>
  refreshing: boolean
  sending: boolean
}

interface DesktopDirectory {
  chats: DesktopChat[]
  projects: DesktopProject[]
  connected: boolean
  error: string
}

const emptyDirectory: DesktopDirectory = { chats: [], projects: [], connected: false, error: '' }

export function useDesktopWorkbench(account: AccountSession, selected: string) {
  const scope = useRef<DesktopScope | null>(null)
  const currentId = useRef(selected)
  currentId.current = selected
  const [directory, setDirectory] = useState(emptyDirectory)
  const [details, setDetails] = useState(new Map<string, DesktopDetail>())
  const [readErrors, setReadErrors] = useState(new Map<string, string>())
  const [reading, setReading] = useState(new Set<string>())
  const [refreshing, setRefreshing] = useState(false)
  const [sending, setSending] = useState(false)
  const [autoSync, setAutoSync] = useState(true)
  const [syncedAt, setSyncedAt] = useState('')

  const markSynced = useCallback(() => setSyncedAt(new Date().toLocaleTimeString('zh-CN', { hour12: false })), [])

  const read = useCallback((id: string, cursor?: string): Promise<void> | undefined => {
    const active = scope.current
    if (!id || !active?.active()) return
    const previous = active.reads.get(id)
    if (previous) return previous
    setReading(ids => new Set(ids).add(id))
    const request = api.get<DesktopDetail>(threadPath(id), {
      signal: active.signal,
      params: cursor ? { cursor } : undefined,
      timeout: 60_000,
    }).then(({ data }) => {
      if (!active.active()) return
      setDetails(items => new Map(items).set(id, mergeDesktopDetail(items.get(id), data, Boolean(cursor))))
      setReadErrors(errors => withoutKey(errors, id))
      markSynced()
    }).catch(error => {
      if (active.active()) setReadErrors(errors => new Map(errors).set(id, desktopError(error)))
    }).finally(() => {
      active.reads.delete(id)
      if (active.active()) setReading(ids => withoutKey(ids, id))
    })
    active.reads.set(id, request)
    return request
  }, [markSynced])

  const refresh = useCallback(async () => {
    const active = scope.current
    if (!active?.active() || active.refreshing) return
    active.refreshing = true
    setRefreshing(true)
    const config = { signal: active.signal, timeout: 60_000 }
    try {
      const [{ data }, { data: projectData }] = await Promise.all([
        api.get<{ pinnedThreads?: DesktopChat[]; threads?: DesktopChat[] }>(threadsPath, config),
        api.get<{ projects: DesktopProject[] }>('/codex/desktop/projects', config),
      ])
      if (!active.active()) return
      const chats = new Map<string, DesktopChat>()
      for (const chat of [...(data.pinnedThreads ?? []), ...(data.threads ?? [])]) {
        if (chat.kind === 'codex' && chat.hostId === 'local' && !chats.has(chat.id)) chats.set(chat.id, chat)
      }
      setDirectory({
        chats: Array.from(chats.values()),
        projects: projectData.projects.filter(project => project.hostId === 'local' && project.path),
        connected: true, error: '',
      })
      markSynced()
      await read(currentId.current)
    } catch (error) {
      if (active.active()) setDirectory(value => ({ ...value, connected: false, error: desktopError(error) }))
    } finally {
      active.refreshing = false
      if (active.active()) setRefreshing(false)
    }
  }, [markSynced, read])

  useEffect(() => {
    const controller = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => {
      if (account.getGeneration() !== generation) controller.abort()
    })
    scope.current = {
      signal: controller.signal,
      active: () => !controller.signal.aborted && account.getGeneration() === generation,
      reads: new Map(), refreshing: false, sending: false,
    }
    void refresh()
    return () => {
      controller.abort()
      stop()
      scope.current = null
    }
  }, [account, refresh])

  useEffect(() => {
    if (directory.connected) void read(selected)
  }, [directory.connected, read, selected])

  useEffect(() => {
    if (!autoSync) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    function schedule() {
      timer = setTimeout(async () => {
        if (!scope.current?.sending) await refresh()
        if (!stopped) schedule()
      }, 10_000)
    }
    schedule()
    return () => { stopped = true; clearTimeout(timer) }
  }, [autoSync, refresh])

  const canSend = directory.connected && (!selected || Boolean(details.get(selected)))

  async function submit(id: string, projectId: string, prompt: string) {
    const active = scope.current
    if (!active?.active() || active.sending || !canSend || !prompt) return
    active.sending = true
    setSending(true)
    try {
      const { data } = await api.post<{ threadId?: string; thread?: { id: string } }>(
        id ? `${threadPath(id)}/messages` : threadsPath,
        { prompt, ...(!id && projectId ? { project_id: projectId } : {}) },
        { signal: active.signal, timeout: 100_000 },
      )
      if (active.active()) return { created: data.threadId || data.thread?.id || '' }
    } catch (error) {
      // A failed confirmation may still mean the desktop received the message. Only an explicit click can submit again.
      if (active.active()) return { error: desktopError(error) }
    } finally {
      active.sending = false
      if (active.active()) setSending(false)
    }
  }

  return {
    ...directory, details, readError: readErrors.get(selected), loading: reading.has(selected),
    refreshing, sending, canSend, autoSync, setAutoSync, syncedAt, refresh, read, submit,
  }
}

function withoutKey<V>(values: Map<string, V>, key: string): Map<string, V>
function withoutKey(values: Set<string>, key: string): Set<string>
function withoutKey<V>(values: Map<string, V> | Set<string>, key: string) {
  const next = values instanceof Map ? new Map(values) : new Set(values)
  next.delete(key)
  return next
}
