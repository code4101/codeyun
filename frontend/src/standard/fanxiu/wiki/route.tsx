import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type MouseEvent } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { QuestionBank } from './QuestionBank'
import { WikiSearch } from './WikiSearch'
import { AUXILIARY_TOP_TAB_KEY, AUXILIARY_WIKI_TABS, isAuxiliaryWikiTab, normalizeWikiTab,
  PAGE_CONFIG_STORAGE_KEY, TOP_WIKI_TABS, type WikiTab } from './wikiTabs'
import type { WikiCatalogActions, WikiCatalogSnapshot } from './wikiCatalogContract'
import type { mountWikiCatalog } from './mountWikiCatalog'
import './wikiShell.css'

const itemFilters = ['quality_name', 'type_key', 'sub_type_key', 'icon_quality', 'icon_name', 'small_icon_quality', 'small_icon_name']

function savedTab() {
  try { return normalizeWikiTab(JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}')?.activeTab) || 'item' }
  catch { return 'item' }
}

export default function WikiRoute(services: ReactRouteServices) {
  const generation = useSyncExternalStore(services.account.subscribe, services.account.getGeneration)
  return <WikiWorkspace key={generation} {...services} />
}

function WikiWorkspace({ account, route, navigation }: ReactRouteServices) {
  const [preferences] = useState(savedTab)
  const [auxiliary, setAuxiliary] = useState<WikiTab>(isAuxiliaryWikiTab(preferences) ? preferences : 'visual')
  const [snapshot, setSnapshot] = useState<WikiCatalogSnapshot | null>(null)
  const [actions, setActions] = useState<WikiCatalogActions | null>(null)
  const [menu, setMenu] = useState<{ href: string; x: number; y: number } | null>(null)
  const tab = normalizeWikiTab(route.query.tab, auxiliary) ?? snapshot?.tab ?? preferences
  const quiz = tab === 'lingquan_quiz'
  const topTab = isAuxiliaryWikiTab(tab) ? AUXILIARY_TOP_TAB_KEY : tab
  const hasSearch = tab !== 'xianyuan' && tab !== 'guide_video' && !quiz

  useEffect(() => { if (isAuxiliaryWikiTab(tab)) setAuxiliary(tab) }, [tab])
  useEffect(() => {
    if (!quiz) return
    setSnapshot(null)
    setActions(null)
    try {
      const config = JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}')
      localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify({ ...config, activeTab: 'lingquan_quiz' }))
    } catch { /* Storage may be unavailable. */ }
  }, [quiz])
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
    if (next !== 'item') for (const filter of itemFilters) delete query[filter]
    if (standalone) query.ui = '1'
    return compatibilityHref({ path: route.path, query, hash: route.hash })
  }

  function tabLink(key: string, target: WikiTab, label: string, selected: boolean) {
    return <a key={key} href={navigation.resolve(tabHref(target))} aria-current={selected ? 'page' : undefined}
      onClick={(event: MouseEvent<HTMLAnchorElement>) => {
        if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey || event.button !== 0) return
        event.preventDefault()
        if (target === tab) return
        if (actions && !quiz && target !== 'lingquan_quiz') actions.chooseTab(target)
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
    {quiz ? <QuestionBank account={account} /> : <>
      {hasSearch && snapshot && actions && <WikiSearch snapshot={snapshot} actions={actions} />}
      <CatalogHost account={account} navigation={navigation} route={route} publish={(view, commands) => {
        setSnapshot(view)
        setActions(commands)
      }} />
    </>}
    {menu && <a className="wiki-category-menu" style={{ left: menu.x, top: menu.y }} href={menu.href}
      target="_blank" rel="noopener noreferrer">独立窗口打开</a>}
  </main>
}

function CatalogHost({ account, navigation, route, publish }: Pick<ReactRouteServices, 'account' | 'navigation' | 'route'> & {
  publish: (snapshot: WikiCatalogSnapshot, actions: WikiCatalogActions) => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<Awaited<ReturnType<typeof mountWikiCatalog>> | null>(null)
  const path = useRef(route.fullPath)
  path.current = route.fullPath
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [attempt, setAttempt] = useState(0)
  useLayoutEffect(() => {
    if (!host.current) return
    const target = host.current
    const controller = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) controller.abort() })
    setError('')
    setReady(false)
    void import('./mountWikiCatalog').then(async module => {
      if (controller.signal.aborted) return
      const initial = path.current
      const instance = await module.mountWikiCatalog(target, account, navigation, initial, controller.signal, (view, commands) => {
        if (!controller.signal.aborted) publish(view, commands)
      })
      if (controller.signal.aborted) { instance.unmount(); return }
      mounted.current = instance
      if (initial !== path.current) instance.setLocation(path.current)
      setReady(true)
    }).catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => { stop(); controller.abort(); mounted.current?.unmount(); mounted.current = null }
  }, [account, navigation, attempt])
  useLayoutEffect(() => mounted.current?.setLocation(route.fullPath), [route.fullPath])
  return <>
    {error ? <p role="alert">{error} <button type="button" onClick={() => setAttempt(value => value + 1)}>重试</button></p>
      : !ready && <p role="status">正在加载图鉴…</p>}
    <div className="wiki-catalog-host" ref={host} />
  </>
}
