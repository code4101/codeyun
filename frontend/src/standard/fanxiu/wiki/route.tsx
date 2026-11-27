import React, { useEffect, useState, useSyncExternalStore, type MouseEvent } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { QuestionBank } from './QuestionBank'
import { WikiSearch } from './WikiSearch'
import { AUXILIARY_TOP_TAB_KEY, AUXILIARY_WIKI_TABS, isAuxiliaryWikiTab, normalizeWikiTab,
  PAGE_CONFIG_STORAGE_KEY, TOP_WIKI_TABS, type WikiTab } from './wikiTabs'
import type { WikiCatalogActions, WikiCatalogSnapshot } from './wikiCatalogContract'
import { itemFilterKeys } from './itemWikiFilters'
import './wikiShell.css'

import type { WikiCatalogWorkspaceProps } from './WikiCatalogWorkspace'

const panelImports = {
  item: () => import('./ItemCatalog'),
  xianyuan: () => import('./XianyuanAtlas'),
  guide_video: () => import('./GuideVideoCatalog'),
  player_profile: () => import('./PlayerProfilePanel'),
  audio: () => import('./AudioCatalog'),
  doupotd_reward: () => import('./DoupoRewardCatalog'),
  digitdoor_enhance: () => import('./DigitDoorEnhanceCatalog'),
  digitdoor_level: () => import('./DigitDoorLevelCatalog'),
  digitdoor: () => import('./DigitDoorCharacterCatalog'),
  doupotd: () => import('./DoupoCharacterCatalog'),
  protocol: () => import('./ProtocolCatalog'),
  asset: () => import('./StaticAssetCatalog'),
  visual: () => import('./VisualAssetCatalog'),
  lingjie: () => import('./LingjieCatalog'),
  mail: () => import('./MailCatalog'),
  storage_bag: () => import('./StorageBagCatalog'),
}

type PanelTab = keyof typeof panelImports
function isPanelTab(tab: WikiTab): tab is PanelTab { return Object.prototype.hasOwnProperty.call(panelImports, tab) }

function savedTab() {
  try { return normalizeWikiTab(JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}')?.activeTab) || 'item' }
  catch { return 'item' }
}

export default function WikiRoute(services: ReactRouteServices) {
  const generation = useSyncExternalStore(services.account.subscribe, services.account.getGeneration)
  return <WikiWorkspace key={generation} {...services} />
}

function WikiWorkspace(services: ReactRouteServices) {
  const { account, route, navigation } = services
  const [preferences] = useState(savedTab)
  const [auxiliary, setAuxiliary] = useState<WikiTab>(isAuxiliaryWikiTab(preferences) ? preferences : 'visual')
  const [snapshot, setSnapshot] = useState<WikiCatalogSnapshot | null>(null)
  const [actions, setActions] = useState<WikiCatalogActions | null>(null)
  const [menu, setMenu] = useState<{ href: string; x: number; y: number } | null>(null)
  const tab = normalizeWikiTab(route.query.tab, auxiliary) ?? snapshot?.tab ?? preferences
  const quiz = tab === 'lingquan_quiz'
  const nativePanel = isPanelTab(tab)
  const native = quiz || nativePanel
  const topTab = isAuxiliaryWikiTab(tab) ? AUXILIARY_TOP_TAB_KEY : tab

  useEffect(() => { if (isAuxiliaryWikiTab(tab)) setAuxiliary(tab) }, [tab])
  useEffect(() => {
    if (!native) return
    setSnapshot(null)
    setActions(null)
    try {
      const config = JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}')
      localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify({ ...config, activeTab: tab }))
    } catch { /* Storage may be unavailable. */ }
  }, [native, tab])
  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(null)
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }
    window.addEventListener('click', close)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', close, true)
    window.addEventListener('keydown', escape)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('resize', close)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('keydown', escape)
    }
  }, [menu])

  function tabHref(next: WikiTab, standalone = false) {
    const query: ReactRouteServices['route']['query'] = { ...route.query, tab: next }
    delete query.id
    if (next !== 'item') for (const filter of itemFilterKeys) delete query[filter]
    if (standalone) query.ui = '1'
    return compatibilityHref({ path: route.path, query, hash: route.hash })
  }

  function tabLink(key: string, target: WikiTab, label: string, selected: boolean) {
    return <a key={key} href={navigation.resolve(tabHref(target))} aria-current={selected ? 'page' : undefined}
      onClick={(event: MouseEvent<HTMLAnchorElement>) => {
        if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || event.button !== 0) return
        event.preventDefault()
        if (target === tab) return
        if (actions && !native && target !== 'lingquan_quiz' && !isPanelTab(target)) actions.chooseTab(target)
        else navigation.replace(tabHref(target))
      }}
      onContextMenu={event => {
        event.preventDefault()
        setMenu({ href: navigation.resolve(tabHref(target, true)), x: Math.max(8, Math.min(event.clientX, innerWidth - 162)),
          y: Math.max(8, Math.min(event.clientY, innerHeight - 46)) })
      }}>{label}</a>
  }

  return <main className={`wiki-shell${tab === 'xianyuan' ? ' wiki-shell-fixed' : ''}`}>
    <h2>凡修图鉴</h2>
    <nav className="wiki-category-links" aria-label="图鉴分类">
      {TOP_WIKI_TABS.map(({ key, label }) => tabLink(key, key === AUXILIARY_TOP_TAB_KEY ? auxiliary : key, label, topTab === key))}
    </nav>
    {topTab === AUXILIARY_TOP_TAB_KEY && <nav className="wiki-category-links wiki-secondary-links" aria-label="逆向资料分类">
      {AUXILIARY_WIKI_TABS.map(({ key, label }) => tabLink(key, key, label, tab === key))}
    </nav>}
    {quiz ? <QuestionBank account={account} /> : nativePanel ? <NativePanel key={tab} tab={tab} services={services} /> : <>
      {snapshot && actions && <WikiSearch snapshot={snapshot} actions={actions} />}
      <CatalogHost account={account} navigation={navigation} route={route} snapshot={snapshot} publish={(view, commands) => {
        setSnapshot(view)
        setActions(commands)
      }} />
    </>}
    {menu && <a className="wiki-category-menu" style={{ left: menu.x, top: menu.y }} href={menu.href}
      target="_blank" rel="noopener noreferrer">独立窗口打开</a>}
  </main>
}

function NativePanel({ tab, services }: { tab: PanelTab; services: ReactRouteServices }) {
  const [Panel, setPanel] = useState<React.ComponentType<ReactRouteServices> | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setError('')
    void panelImports[tab]().then(module => {
      if (!cancelled) setPanel(() => module.default)
    }).catch(failure => { if (!cancelled) setError(errorMessage(failure)) })
    return () => { cancelled = true }
  }, [tab, attempt])
  if (error) return <p role="alert">{error} <button type="button" onClick={() => setAttempt(value => value + 1)}>重试</button></p>
  return Panel ? <div className={`wiki-panel-host wiki-panel-${tab}`}><Panel {...services} /></div>
    : <p role="status">正在加载图鉴…</p>
}

function CatalogHost(props: WikiCatalogWorkspaceProps) {
  const [Workspace, setWorkspace] = useState<React.ComponentType<WikiCatalogWorkspaceProps> | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let cancelled = false
    setError('')
    void import('./WikiCatalogWorkspace').then(module => {
      if (!cancelled) setWorkspace(() => module.default)
    }).catch(failure => { if (!cancelled) setError(errorMessage(failure)) })
    return () => { cancelled = true }
  }, [attempt])
  if (error) return <p role="alert">{error} <button type="button" onClick={() => setAttempt(value => value + 1)}>重试</button></p>
  return Workspace ? <Workspace {...props} /> : <p role="status">正在加载图鉴…</p>
}
