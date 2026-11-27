import React, { lazy, Suspense, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { AccountSession } from '@/features/account/accountSession'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import type { ReactRouteServices } from '@/router/reactRoute'
import ResourceOverview from './ResourceOverview'
import './aiConfig.css'

type ConfigView = 'overview' | 'providers' | 'apps'
const savedAssetMode = 'codeyun_ai_config_asset_mode'
const AiAppSettings = lazy(() => import('./AiAppSettings'))
const loadProviderSettings = () => import('./mountConfigSettings')
const views: { key: ConfigView; label: string }[] = [
  { key: 'overview', label: '聚合查看' }, { key: 'providers', label: '来源' }, { key: 'apps', label: '业务' },
]

function getView(value: unknown): ConfigView {
  if (value === 'providers' || value === 'apps' || value === 'overview') return value
  try { return localStorage.getItem(savedAssetMode) === 'apps' ? 'apps' : 'overview' }
  catch { return 'overview' }
}

export default function AiConfigRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <ConfigWorkspace key={generation} {...services} />
}

function ConfigWorkspace({ account, route, navigation }: ReactRouteServices) {
  const current = getView(route.query.view)
  const provider = current === 'providers' && typeof route.query.provider === 'string' ? route.query.provider : ''

  function show(view: ConfigView, providerId = '') {
    if (view === current && providerId === provider) return
    try { localStorage.setItem(savedAssetMode, view === 'apps' ? 'apps' : 'providers') } catch { /* storage can be unavailable */ }
    const query: BrowserQuery = { ...route.query, view }
    if (providerId) query.provider = providerId
    else delete query.provider
    navigation.replace(compatibilityHref({ path: route.path, query, hash: route.hash }))
  }

  return <main className="ai-config-workspace">
    <h1>AI配置</h1>
    <nav className="ai-config-views" aria-label="AI 配置视图">
      {views.map(view => <button key={view.key} type="button" aria-pressed={current === view.key}
        onClick={() => show(view.key)}>{view.label}</button>)}
    </nav>
    {current === 'overview'
      ? <ResourceOverview account={account} openProvider={id => show('providers', id)} />
      : current === 'apps'
        ? <Suspense fallback={<p role="status">正在加载配置…</p>}><AiAppSettings account={account} /></Suspense>
        : <SettingsHost key={provider} account={account} provider={provider} overview={() => show('overview')} />}
  </main>
}

function SettingsHost({ account, provider, overview }: {
  account: AccountSession
  provider: string
  overview: () => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const showOverview = useRef(overview)
  showOverview.current = overview
  const [ready, setReady] = useState(false)
  const [failed, setFailed] = useState(false)
  const [retry, setRetry] = useState(0)

  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const generation = account.getGeneration()
    let active = true
    let unmount: (() => void) | undefined
    const isCurrent = () => active && account.getGeneration() === generation
    function close() {
      active = false
      unmount?.()
      unmount = undefined
    }
    const stop = account.subscribe(() => { if (!isCurrent()) close() })
    setReady(false)
    setFailed(false)
    void loadProviderSettings().then(({ mountConfigSettings }) => {
      if (!isCurrent()) return
      unmount = mountConfigSettings(element, account, provider, isCurrent, () => showOverview.current())
      setReady(true)
    }).catch(() => { if (isCurrent()) setFailed(true) })
    return () => { stop(); close() }
  }, [account, provider, retry])

  return <>
    {failed ? <p role="alert">无法加载配置视图。 <button type="button" onClick={() => setRetry(value => value + 1)}>重试</button></p>
      : !ready && <p role="status">正在加载配置…</p>}
    <div ref={host} />
  </>
}
