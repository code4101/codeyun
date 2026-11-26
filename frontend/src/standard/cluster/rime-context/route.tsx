import React, { useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import type { CorpusWorkspace } from './CorpusWorkspace'
import { rimeView, type CorpusView, type RimeView } from './rimeView'
import { PerformanceView, RuntimeConfigView } from './runtimeViews'
import { WeightCompareView, type WeightCompareDraft } from './WeightCompareView'
import { PredictionIndexView, initialIndexDraft } from './PredictionIndexView'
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
          : <CorpusSurface key={entryId} account={account} entryId={entryId} view={view} navigation={navigation} />}
      </>}
  </div>
}

function CorpusSurface({ account, entryId, view, navigation }: {
  account: AccountSession; entryId: string; view: CorpusView; navigation: RouteNavigation
}) {
  const [visitedArticles, setVisitedArticles] = useState(view === 'articles')
  const [indexDraft, setIndexDraft] = useState(initialIndexDraft)
  const [weightDraft, setWeightDraft] = useState<WeightCompareDraft>({ source: 'snapshot', text: '采用\n才用' })
  useLayoutEffect(() => { if (view === 'articles') setVisitedArticles(true) }, [view])
  return <>
    {(view === 'articles' || visitedArticles) && <CorpusHost account={account} entryId={entryId}
      active={view === 'articles'} navigation={navigation} />}
    {view === 'index' && <PredictionIndexView account={account} entryId={entryId} draft={indexDraft} changeDraft={setIndexDraft} />}
    {view === 'weight' && <WeightCompareView account={account} entryId={entryId} draft={weightDraft} changeDraft={setWeightDraft} />}
  </>
}

function CorpusHost({ account, entryId, active, navigation }: {
  account: AccountSession; entryId: string; active: boolean; navigation: RouteNavigation
}) {
  const [Workspace, setWorkspace] = useState<typeof CorpusWorkspace | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    void import('./CorpusWorkspace').then(module => {
      if (alive) setWorkspace(() => module.CorpusWorkspace)
    }).catch(failure => { if (alive) setError(errorMessage(failure)) })
    return () => { alive = false }
  }, [attempt])

  if (Workspace) return <Workspace account={account} entryId={entryId} active={active} navigation={navigation} />
  if (!active) return null
  return error
    ? <p className="rime-native-message" role="alert">{error} <button type="button" onClick={() => {
      setError('')
      setAttempt(attempt + 1)
    }}>重试</button></p>
    : <p className="rime-native-message" role="status">正在加载语料工作区…</p>
}
