import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties, type FormEvent } from 'react'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ALL_HISTORY_DEVICES, HISTORY_PAGE_SIZE, historyTimestamp, loadHistoryIndex, threadKey, type HistoryIndex, type HistoryThread } from './historyIndex'
import type { HistoryPanelState, MountedHistoryPanels, ThreadSurfaces } from './historyPanels'
import './codexHistory.css'

const emptyIndex: HistoryIndex = { threads: [], total: 0 }
const dateTime = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit',
})

export default function CodexHistoryRoute(services: ReactRouteServices) {
  const { account, route } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const entryId = typeof route.query.entryId === 'string' ? route.query.entryId.trim() : ''
  const root = typeof route.query.rootDir === 'string' ? route.query.rootDir.trim() : ''
  return <CodexHistory key={JSON.stringify([generation, entryId, root])} services={services} initialEntry={entryId} initialRoot={root} />
}

function CodexHistory({ services, initialEntry, initialRoot }: {
  services: ReactRouteServices
  initialEntry: string
  initialRoot: string
}) {
  const { account, navigation } = services
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [devices, setDevices] = useState<Device[]>([])
  const [deviceError, setDeviceError] = useState('')
  const [loadingDevices, setLoadingDevices] = useState(true)
  const [deviceAttempt, setDeviceAttempt] = useState(0)
  const [entryId, setEntryId] = useState('')
  const [rootInput, setRootInput] = useState(initialRoot)
  const [requestedRoot, setRequestedRoot] = useState<string | undefined>(initialRoot || undefined)
  const [page, setPage] = useState(1)
  const [refresh, setRefresh] = useState(0)
  const [index, setIndex] = useState(emptyIndex)
  const [loadingIndex, setLoadingIndex] = useState(false)
  const [indexError, setIndexError] = useState('')
  const [selected, setSelected] = useState<HistoryThread | null>(null)
  const [surfaces, setSurfaces] = useState<ThreadSurfaces>({})
  const workloadHost = useRef<HTMLDivElement>(null)
  const detailHost = useRef<HTMLDivElement>(null)
  const panels = useRef<MountedHistoryPanels | null>(null)
  const [panelsError, setPanelsError] = useState('')
  const [panelsReady, setPanelsReady] = useState(false)
  const [panelsAttempt, setPanelsAttempt] = useState(0)

  const isAll = entryId === ALL_HISTORY_DEVICES
  const source = useMemo(() => {
    const entries = isAll ? devices : devices.filter(device => device.id === entryId)
    return entries.length ? { entryId, devices: entries, rootDir: isAll ? undefined : requestedRoot } : null
  }, [devices, entryId, isAll, requestedRoot])
  const showWorkspace = devices.length > 0
  const panelState = useMemo<HistoryPanelState>(() => ({
    source, selected, threads: index.threads, refresh,
  }), [source, selected, index.threads, refresh])
  const latestPanelState = useRef(panelState)
  latestPanelState.current = panelState

  useEffect(() => {
    const generation = account.getGeneration()
    const request = new AbortController()
    const stop = account.subscribe(() => {
      if (account.getGeneration() !== generation) request.abort()
    })
    setLoadingDevices(true)
    setDeviceError('')
    void fetchDevices(request.signal).then(entries => {
      if (request.signal.aborted) return
      const initialIsKnown = entries.some(device => device.id === initialEntry)
      const defaultEntry = entries.length > 1 ? ALL_HISTORY_DEVICES : (entries[0]?.id ?? '')
      const entry = initialIsKnown ? initialEntry : defaultEntry
      const root = entry !== ALL_HISTORY_DEVICES && (initialIsKnown || !initialEntry) ? initialRoot : ''
      setEntryId(entry)
      setRootInput(root)
      setRequestedRoot(root || undefined)
      setDevices(entries)
    }).catch(reason => {
      if (!request.signal.aborted) setDeviceError(errorMessage(reason))
    }).finally(() => {
      if (!request.signal.aborted) setLoadingDevices(false)
    })
    return () => { stop(); request.abort() }
  }, [account, deviceAttempt, initialEntry, initialRoot])

  useEffect(() => {
    if (!source) return
    const generation = account.getGeneration()
    const request = new AbortController()
    const stop = account.subscribe(() => {
      if (account.getGeneration() !== generation) request.abort()
    })
    setLoadingIndex(true)
    setIndexError('')
    void loadHistoryIndex(source, page, request.signal).then(payload => {
      if (request.signal.aborted) return
      const lastPage = Math.max(1, Math.ceil(payload.total / HISTORY_PAGE_SIZE))
      if (page > lastPage) { setPage(lastPage); return }
      setIndex(payload)
      setRootInput(input => input.trim() === (source.rootDir || '') ? payload.rootDir || '' : input)
      setSelected(current => {
        const existing = current && payload.threads.find(thread => threadKey(thread) === threadKey(current))
        return existing || payload.threads[0] || null
      })
    }).catch(reason => {
      if (request.signal.aborted) return
      setIndex(emptyIndex)
      setSelected(null)
      setIndexError(errorMessage(reason))
    }).finally(() => {
      if (!request.signal.aborted) setLoadingIndex(false)
    })
    return () => { stop(); request.abort() }
  }, [account, source, page, refresh])

  useLayoutEffect(() => {
    const workload = workloadHost.current
    const detail = detailHost.current
    if (!showWorkspace || !workload || !detail) return
    const request = new AbortController()
    const generation = account.getGeneration()
    const discard = () => {
      request.abort()
      panels.current?.unmount()
      panels.current = null
    }
    const stop = account.subscribe(() => { if (account.getGeneration() !== generation) discard() })
    setPanelsError('')
    setPanelsReady(false)
    void import('./mountHistoryPanels').then(({ mountHistoryPanels }) => {
      if (request.signal.aborted) return
      panels.current = mountHistoryPanels({ workload, detail }, latestPanelState.current, request.signal, setSurfaces)
      setPanelsReady(true)
    }).catch(reason => { if (!request.signal.aborted) setPanelsError(errorMessage(reason)) })
    return () => { stop(); discard() }
  }, [account, showWorkspace, panelsAttempt])
  useLayoutEffect(() => { panels.current?.update(panelState) }, [panelState])

  function clearSelection() {
    setIndex(emptyIndex)
    setSelected(null)
  }

  function changeDevice(value: string) {
    clearSelection()
    setPage(1)
    setEntryId(value)
    setRootInput('')
    setRequestedRoot(undefined)
  }

  function reload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const root = isAll ? undefined : rootInput.trim() || undefined
    const knownRoot = requestedRoot || index.rootDir
    if (root !== knownRoot) {
      clearSelection()
      setPage(1)
      setRequestedRoot(root)
    }
    setRefresh(value => value + 1)
  }

  function changePage(value: number) {
    clearSelection()
    setPage(value)
  }

  return <div className="codex-page">
    {!showWorkspace ? <section className="codex-empty">
      {loadingDevices ? <p role="status">正在读取设备…</p> : deviceError ? <>
        <p role="alert">{deviceError}</p>
        <button type="button" className="codex-history-button" onClick={() => setDeviceAttempt(value => value + 1)}>重试</button>
      </> : <>
        <h2>先添加设备</h2>
        <p>选择集群设备后，可读取该设备上的 Codex 历史与工时。</p>
        <button type="button" className="codex-history-button" onClick={() => navigation.push('/cluster/runtime')}>去运行管理</button>
      </>}
    </section> : <section className="codex-shell">
      {user?.is_superuser && <button type="button" className="codex-history-button codex-history-workbench"
        onClick={() => navigation.push('/cluster/codex/workbench')}>打开 Codex 工作台</button>}
      <section className="codex-toolbar">
        <form className="codex-toolbar-row" onSubmit={reload}>
          <div className="codex-field">
            <label className="codex-field-label" htmlFor="codex-history-device">设备</label>
            <select id="codex-history-device" className="codex-field-control codex-history-control" value={entryId}
              onChange={event => changeDevice(event.target.value)}>
              {devices.length > 1 && <option value={ALL_HISTORY_DEVICES}>全部设备</option>}
              {devices.map(device => <option key={device.id} value={device.id}>{device.name || device.device_id}</option>)}
            </select>
          </div>
          <div className="codex-field">
            <label className="codex-field-label" htmlFor="codex-history-root" title="填写 .codex 文件夹路径">Codex 根目录</label>
            <input id="codex-history-root" className="codex-field-control codex-history-control" value={rootInput} disabled={isAll}
              placeholder={isAll ? '全部设备使用各自默认 .codex' : '留空时使用设备默认 .codex'}
              onChange={event => setRootInput(event.target.value)} />
          </div>
          <button type="submit" className="codex-history-button" disabled={loadingIndex}>刷新</button>
        </form>
        {panelsError ? <p role="alert" className="codex-error-banner">
          {panelsError} <button type="button" onClick={() => setPanelsAttempt(value => value + 1)}>重试工作统计与消息</button>
        </p> : !panelsReady && <p role="status">正在加载工作统计与消息…</p>}
        <div ref={workloadHost} />
        {(indexError || index.warning) && <p role="alert" className="codex-error-banner">{indexError || index.warning}</p>}
      </section>
      <section className="codex-workspace">
        <HistoryThreads index={index} page={page} loading={loadingIndex} isAll={isAll} selected={selected} surfaces={surfaces}
          onPageChange={changePage} onSelect={thread => setSelected({ ...thread })} />
        <div ref={detailHost} className="codex-history-detail-host" />
      </section>
    </section>}
  </div>
}

function HistoryThreads({
  index, page, loading, isAll, selected, surfaces, onPageChange, onSelect,
}: {
  index: HistoryIndex
  page: number
  loading: boolean
  isAll: boolean
  selected: HistoryThread | null
  surfaces: ThreadSurfaces
  onPageChange: (page: number) => void
  onSelect: (thread: HistoryThread) => void
}) {
  const offset = (page - 1) * HISTORY_PAGE_SIZE
  const pages = Math.ceil(index.total / HISTORY_PAGE_SIZE)
  const selectedKey = selected && threadKey(selected)
  return <article className="codex-pane codex-pane-threads" aria-label="会话" aria-busy={loading}>
    <header className="codex-pane-header">
      <span>会话</span>
      <small>{index.total ? `第 ${page}/${pages} 页 · ${index.total} 条` : '0 条'}</small>
    </header>
    {index.total > 0 && <div className="codex-thread-pagination">
      <span className="codex-thread-pagination-text">{offset + 1}-{offset + index.threads.length} / {index.total}</span>
      <StandardPagination page={page} pageSize={HISTORY_PAGE_SIZE} total={index.total} showPageSize={false}
        disabled={loading} onPageChange={onPageChange} />
    </div>}
    <div className="codex-pane-scroll codex-history-thread-scroll">
      {!index.threads.length && <p className="codex-history-empty" role="status">
        {loading ? '正在读取会话…' : '当前根目录下还没有会话'}
      </p>}
      {index.threads.map(thread => {
        const key = threadKey(thread)
        const timestamp = historyTimestamp(thread.updated_at)
        return <button key={key} type="button" className={key === selectedKey ? 'codex-thread-item is-active' : 'codex-thread-item'}
          aria-pressed={key === selectedKey} style={surfaces[key] as CSSProperties | undefined} onClick={() => onSelect(thread)}>
          <span className="codex-thread-top">
            <span className="codex-thread-title">{thread.title}</span>
            {thread.archived && <small className="codex-history-tag">归档</small>}
          </span>
          {thread.preview && <span className="codex-thread-preview">{thread.preview}</span>}
          <span className="codex-thread-footer">
            <span className="codex-thread-source">
              {[thread.project_label, thread.project_secondary_label, isAll && thread.source_device_name].filter(Boolean).join(' · ')}
            </span>
            <span className="codex-thread-meta">{timestamp ? dateTime.format(timestamp) : '未记录'}</span>
          </span>
        </button>
      })}
    </div>
  </article>
}
