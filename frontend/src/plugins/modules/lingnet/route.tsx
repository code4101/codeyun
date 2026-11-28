import React, { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { lingnetGroups, lingnetTabFromHash, rememberLingnetTab, savedLingnetTab, type LingnetTab } from './lingnetNavigation'
import { lingnetHelp } from './lingnetHelp'
import { LingnetCodeSync } from './LingnetCodeSync'
import { createLingnetHostApi } from './lingnetHostApi'
import type { LingnetPanelsState, mountLingnetPanels } from './mountLingnetPanels'
import './lingnetRoute.css'

declare const __LINGNET_UI_VERSION__: string
const uiVersion = typeof __LINGNET_UI_VERSION__ === 'string' ? __LINGNET_UI_VERSION__ : 'development'
const CollectionPanel = lazy(() => import('./LingnetCollection'))
const MemoryPanel = lazy(() => import('./LingnetMemory'))
const SkillsPanel = lazy(() => import('./LingnetSkills'))
const DeviceSettings = lazy(() => import('./LingnetDeviceSettings'))
const Combos = lazy(() => import('./LingnetCombos'))
const HelpContent = lazy(() => import('./LingnetHelpContent'))
type Runtime = { api: ReturnType<typeof createLingnetHostApi>; signal: AbortSignal }
type WorkspaceServices = ReactRouteServices & { sessionReturnHash?: string; hostedPanel?: { visible: boolean; actions: HTMLElement | null } }

export default function LingnetRoute(services: WorkspaceServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <LingnetWorkspace key={generation} {...services} />
}

function LingnetWorkspace({ account, route, navigation, sessionReturnHash, hostedPanel }: WorkspaceServices) {
  const [preferred, setPreferred] = useState(savedLingnetTab)
  const active = lingnetTabFromHash(route.hash) ?? preferred
  const [visited, visit] = useState<LingnetTab[]>([active])
  const activated = visited.includes(active) ? visited : [...visited, active]
  const locations = useRef(new Map<LingnetTab, string>())
  const [helpOpen, setHelpOpen] = useState(false)
  const [help, setHelp] = useState<{ tab: LingnetTab; text?: string; error?: string } | null>(null)
  const docs = lingnetHelp(active)
  const dialog = useRef<HTMLDialogElement>(null)
  const panels = useRef<HTMLDivElement>(null)
  const mounted = useRef<Awaited<ReturnType<typeof mountLingnetPanels>> | null>(null)
  const [runtime, setRuntime] = useState<Runtime>()
  const [ready, setReady] = useState(false)
  const [failure, setFailure] = useState('')
  const [attempt, retry] = useState(0)
  const visible = hostedPanel?.visible ?? true

  useLayoutEffect(() => {
    if (lingnetTabFromHash(route.hash) === active) locations.current.set(active, route.hash)
    if (!visited.includes(active)) visit(current => [...current, active])
  }, [active, route.hash, visited])

  function href(hash: string) { return compatibilityHref({ path: route.path, query: route.query, hash }) }
  function linkHash(tab: LingnetTab) { return tab === 'sessions' && sessionReturnHash ? sessionReturnHash : `#${tab}` }
  function navigateHash(hash: string, replace = false) {
    if (hash === route.hash || !hash.startsWith('#')) return
    navigation[replace ? 'replace' : 'push'](href(hash))
  }
  function select(event: React.MouseEvent<HTMLAnchorElement>, tab: LingnetTab) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    rememberLingnetTab(tab)
    setPreferred(tab)
    if (lingnetTabFromHash(route.hash) !== tab) navigateHash(locations.current.get(tab) ?? linkHash(tab), true)
  }

  useEffect(() => {
    if (!visible || !helpOpen || !docs) return
    let live = true
    setHelp(null)
    void docs().then(text => { if (live) setHelp({ tab: active, text }) })
      .catch(error => { if (live) setHelp({ tab: active, error: errorMessage(error) }) })
    return () => { live = false }
  }, [active, docs, helpOpen, visible])

  useLayoutEffect(() => {
    const view = dialog.current
    if (!view) return
    if (visible && helpOpen && !view.open) view.showModal()
    else if ((!visible || !helpOpen) && view.open) view.close()
  }, [helpOpen, visible])

  const legacyActive = !hostedPanel && active === 'sessions'
  const legacyRequested = !hostedPanel && activated.includes('sessions')
  const current: LingnetPanelsState = {
    active: legacyActive,
    hash: active === 'sessions' ? route.hash : locations.current.get('sessions') ?? '',
  }
  const latest = useRef({ current, navigateHash })
  latest.current = { current, navigateHash }

  useLayoutEffect(() => {
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const unsubscribe = account.subscribe(() => { if (generation !== account.getGeneration()) lifetime.abort() })
    setRuntime({ api: createLingnetHostApi(account, lifetime.signal), signal: lifetime.signal })
    return () => { unsubscribe(); lifetime.abort() }
  }, [account])

  useLayoutEffect(() => {
    const host = panels.current
    if (!host || !legacyRequested || !runtime || runtime.signal.aborted) return
    const { api, signal } = runtime
    const dispose = () => {
      mounted.current?.unmount()
      mounted.current = null
    }
    let live = true
    signal.addEventListener('abort', dispose, { once: true })
    setReady(false)
    setFailure('')
    void import('./mountLingnetPanels').then(async ({ mountLingnetPanels }) => {
      if (!live || signal.aborted) return
      const workspace = await mountLingnetPanels(host, api, signal, latest.current.current,
        (hash, replace) => { if (live && !signal.aborted) latest.current.navigateHash(hash, replace) })
      if (!live || signal.aborted) { workspace.unmount(); return }
      mounted.current = workspace
      workspace.update(latest.current.current)
      setReady(true)
    }).catch(error => { if (live && !signal.aborted) setFailure(errorMessage(error)) })
    return () => { live = false; signal.removeEventListener('abort', dispose); dispose() }
  }, [legacyRequested, runtime, attempt])

  useLayoutEffect(() => { mounted.current?.update(current) })

  const actions = <>
    {runtime && <LingnetCodeSync {...runtime} />}
    {docs && <button className="lingnet-route-help-button" type="button" onClick={() => setHelpOpen(true)}
      aria-label="这一页的说明" title="这一页的说明">?</button>}
  </>
  return <section className="lingnet lingnet-route" data-lingnet-ui-version={uiVersion}>
    {hostedPanel ? visible && hostedPanel.actions && createPortal(actions, hostedPanel.actions) : <header className="lingnet-route-header">
      <nav aria-label="灵网主导航">
        {lingnetGroups.map((group, index) => <React.Fragment key={group[0].key}>
          {index > 0 && <span className="lingnet-route-separator" aria-hidden="true" />}
          {group.map(tab => <a href={href(linkHash(tab.key))} key={tab.key} title={tab.hint}
            aria-current={tab.key === active ? 'page' : undefined} onClick={event => select(event, tab.key)}>{tab.label}</a>)}
        </React.Fragment>)}
      </nav>
      {actions}
    </header>}
    {legacyActive && (failure ? <p role="alert">{failure} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : !ready && <p role="status">正在加载灵网工作区…</p>)}
    {runtime && activated.includes('collection') && <section className="lingnet-panel" hidden={active !== 'collection'}>
      <Suspense fallback={<p role="status">正在加载评论收藏…</p>}>
        <CollectionPanel {...runtime} href={href} onOpenSession={navigateHash} />
      </Suspense>
    </section>}
    {runtime && activated.includes('memory') && <section className="lingnet-panel" hidden={active !== 'memory'}>
      <Suspense fallback={<p role="status">正在加载记忆…</p>}>
        <MemoryPanel {...runtime} />
      </Suspense>
    </section>}
    {runtime && activated.includes('skills') && <section className="lingnet-panel" hidden={active !== 'skills'}>
      <Suspense fallback={<p role="status">正在加载技能…</p>}>
        <SkillsPanel {...runtime} />
      </Suspense>
    </section>}
    {runtime && activated.includes('node') && <section className="lingnet-panel" hidden={active !== 'node'}>
      <Suspense fallback={<p role="status">正在加载设备设置…</p>}>
        <DeviceSettings {...runtime} active={visible && active === 'node'} />
      </Suspense>
    </section>}
    {runtime && activated.includes('combos') && <section className="lingnet-panel" hidden={active !== 'combos'}>
      <Suspense fallback={<p role="status">正在加载 AI 搭配…</p>}>
        <Combos {...runtime} active={visible && active === 'combos'} />
      </Suspense>
    </section>}
    {!hostedPanel && <div className="lingnet-panels" ref={panels} hidden={!legacyActive} />}
    <dialog className="lingnet-route-help" ref={dialog} aria-label="这一页的说明"
      onClose={() => setHelpOpen(false)} onCancel={event => { event.preventDefault(); setHelpOpen(false) }}
      onClick={event => { if (event.target === event.currentTarget) setHelpOpen(false) }}>
      <div className="lingnet-route-help-inner">
        <button type="button" onClick={() => setHelpOpen(false)}>关闭</button>
        {helpOpen && (docs ? (help?.tab === active && help.error ? <p role="alert">{help.error}</p>
          : <Suspense fallback={<p role="status">正在加载说明…</p>}>
            {help?.tab === active && help.text !== undefined ? <HelpContent text={help.text} /> : <p role="status">正在加载说明…</p>}
          </Suspense>) : <p>此页暂无说明。</p>)}
      </div>
    </dialog>
  </section>
}
