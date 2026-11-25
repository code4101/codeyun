import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import type { mountCorpus } from './mountCorpus'
import { rimeView, type CorpusView, type RimeView } from './rimeView'
import { PerformanceView, RuntimeConfigView } from './runtimeViews'
import './rimeWorkspace.css'

const views: Array<{ view: RimeView; label: string }> = [
  { view: 'articles', label: '语料管理' }, { view: 'index', label: '预测索引' },
  { view: 'weight', label: '权重对比' }, { view: 'config', label: '运行配置' }, { view: 'perf', label: '性能调试' },
]

export default function RimeContextRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <RimeWorkspace key={generation} {...services} />
}

function RimeWorkspace({ account, navigation, route }: ReactRouteServices) {
  const [devices, setDevices] = useState<Device[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const initial = Array.isArray(route.query.entry_id) ? route.query.entry_id[0] : route.query.entry_id
  const entryId = typeof initial === 'string' && initial ? initial
    : devices?.find(device => device.mode === 'local')?.id ?? devices?.[0]?.id ?? ''
  const allowed = Boolean(entryId && devices?.some(device => device.id === entryId))
  const view = rimeView(route.query.view)

  useEffect(() => {
    const pending = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) pending.abort() })
    setError('')
    setDevices(null)
    void fetchDevices(pending.signal).then(entries => {
      if (!pending.signal.aborted) setDevices(entries)
    }).catch(failure => { if (!pending.signal.aborted) setError(errorMessage(failure)) })
    return () => { stop(); pending.abort() }
  }, [account, attempt])

  function viewPath(target: RimeView) {
    const query: BrowserQuery = { ...route.query, entry_id: entryId }
    if (target === 'articles') delete query.view
    else query.view = target
    return compatibilityHref({ path: route.path, hash: route.hash, query })
  }

  useEffect(() => {
    if (!allowed) return
    if (route.query.entry_id !== entryId || route.query.view !== (view === 'articles' ? undefined : view)) {
      navigation.replace(viewPath(view))
    }
  }, [allowed, entryId, navigation, route.fullPath, view])

  return <div className="rime-workspace-shell">
    {error ? <p className="rime-native-message" role="alert">{error} <button type="button" onClick={() => setAttempt(attempt + 1)}>重试</button></p>
      : !devices ? <p className="rime-native-message" role="status">正在读取设备…</p>
      : !devices.length ? <p className="rime-native-message">当前没有可用设备，请先在运行管理里添加本机或远程设备。</p>
      : !allowed ? <p className="rime-native-message" role="alert">当前账号无法访问指定设备。</p>
      : <>
        <nav className="rime-native-tabs" aria-label="小狼毫输入法视图">
          {views.map(item => <button key={item.view} type="button" aria-pressed={view === item.view}
            onClick={() => { if (view !== item.view) navigation.replace(viewPath(item.view)) }}>{item.label}</button>)}
        </nav>
        {view === 'config' ? <RuntimeConfigView key={entryId} account={account} entryId={entryId} />
          : view === 'perf' ? <PerformanceView key={entryId} account={account} entryId={entryId} />
          : <CorpusHost key={entryId} account={account} entryId={entryId} view={view} navigation={navigation} />}
      </>}
  </div>
}

function CorpusHost({ account, entryId, view, navigation }: {
  account: AccountSession; entryId: string; view: CorpusView; navigation: RouteNavigation
}) {
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<ReturnType<typeof mountCorpus> | null>(null)
  const desired = useRef(view)
  desired.current = view
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const generation = account.getGeneration()
    let active = true
    const canSave = () => generation === account.getGeneration()
    const destroy = () => {
      active = false
      mounted.current?.unmount()
      mounted.current = null
    }
    const stop = account.subscribe(() => { if (!canSave()) destroy() })
    setReady(false)
    setError('')
    void import('./mountCorpus').then(module => {
      if (!active || !canSave()) return
      mounted.current = module.mountCorpus(element, entryId, desired.current, canSave)
      setReady(true)
    }).catch(failure => { if (active) setError(errorMessage(failure)) })
    return () => { stop(); destroy() }
  }, [account, entryId, attempt])
  useLayoutEffect(() => { mounted.current?.update(view) }, [view])
  useLayoutEffect(() => navigation.beforeLeave?.(async () => await mounted.current?.flush() ?? true), [navigation])

  return <>
    {error ? <p className="rime-native-message" role="alert">{error} <button type="button" onClick={() => setAttempt(attempt + 1)}>重试</button></p>
      : !ready && <p className="rime-native-message" role="status">正在加载语料工作区…</p>}
    <div ref={host} className="rime-corpus-host" />
  </>
}
