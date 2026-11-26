import React, { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import type { FreebillSheetWorkbookSheet } from '@/api/freebill'
import type { AccountSession } from '@/features/account/accountSession'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { mountNoteSheetWorkspace } from '../../notes/components/mountNoteSheetWorkspace'
import type { NoteSheetWorkspaceProps } from '../../notes/components/noteSheetWorkspaceController'
import './freebillSheetPanel.css'

export interface FreebillSheetTab {
  key: string
  label: string
  emptyText: string
  sheet: FreebillSheetWorkbookSheet | null
  workspaceKey: string
  workspace: NoteSheetWorkspaceProps | null
}

export interface FreebillSheetPanelView {
  active: string
  tabs: readonly FreebillSheetTab[]
}

export interface FreebillSheetPanelActions {
  select(key: string): void
  openWorkbook(sheet: FreebillSheetWorkbookSheet): void
  notifyLoading(): void
}

type Workspace = ReturnType<typeof mountNoteSheetWorkspace>

function SheetWorkspace({ workspace, account, keyName, controllers }: {
  workspace: NoteSheetWorkspaceProps
  account: AccountSession
  keyName: string
  controllers: Map<string, Workspace>
}) {
  const host = useRef<HTMLDivElement>(null)
  const current = useRef(workspace)
  current.current = workspace
  useEffect(() => {
    let active = true
    let mounted: Workspace | undefined
    queueMicrotask(() => {
      if (!active || !host.current) return
      mounted = mountNoteSheetWorkspace(host.current, current.current, account, {}, 'freebill-sheet-workspace')
      controllers.set(keyName, mounted)
    })
    return () => {
      active = false
      if (controllers.get(keyName) === mounted) controllers.delete(keyName)
      mounted?.dispose()
    }
  }, [account, controllers, keyName])
  useEffect(() => { controllers.get(keyName)?.controller.update(workspace) }, [workspace, controllers, keyName])
  return <div ref={host} className="freebill-sheet-host" />
}

export default function FreebillSheetPanel({ view, actions, account, filter, emptyText }: {
  view: FreebillSheetPanelView
  actions: FreebillSheetPanelActions
  account: AccountSession
  filter: ReactNode
  emptyText: string
}) {
  const id = useId()
  const nav = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const menuElement = useRef<HTMLDivElement>(null)
  const controllers = useRef(new Map<string, Workspace>()).current
  const [menu, setMenu] = useState<{ key: string; x: number; y: number } | null>(null)
  const [scroll, setScroll] = useState({ overflow: false, previous: false, next: false })
  const selected = view.tabs.find(tab => tab.key === view.active)

  function measureScroll() {
    const track = list.current
    const viewport = nav.current
    if (!track || !viewport) return
    const overflow = track.scrollWidth > viewport.clientWidth + 1
    const previous = overflow && track.scrollLeft > 1
    const next = overflow && track.scrollLeft + track.clientWidth < track.scrollWidth - 1
    setScroll(old => old.overflow === overflow && old.previous === previous && old.next === next ? old : { overflow, previous, next })
  }

  useLayoutEffect(() => {
    const track = list.current
    if (!track || !nav.current) return
    const unregister = registerContextMenuSurface(track, { selector: '[role="tab"]' })
    function shiftWheel(event: WheelEvent) {
      if (!event.shiftKey || !event.deltaY || !track) return
      const next = Math.max(0, Math.min(track.scrollLeft + event.deltaY, track.scrollWidth - track.clientWidth))
      if (next === track.scrollLeft) return
      event.preventDefault()
      track.scrollLeft = next
    }
    track.addEventListener('wheel', shiftWheel, { passive: false })
    const observer = new ResizeObserver(measureScroll)
    observer.observe(nav.current)
    observer.observe(track)
    measureScroll()
    return () => {
      unregister()
      observer.disconnect()
      track.removeEventListener('wheel', shiftWheel)
    }
  }, [])

  useLayoutEffect(() => {
    const track = list.current
    const activeTab = track?.querySelector('[aria-selected="true"]')
    if (!track || !activeTab) return
    const viewport = track.getBoundingClientRect()
    const tab = activeTab.getBoundingClientRect()
    if (tab.right > viewport.right) track.scrollLeft += tab.right - viewport.right
    else if (tab.left < viewport.left) track.scrollLeft += tab.left - viewport.left
    measureScroll()
  }, [view.active, scroll.overflow])

  useEffect(() => {
    if (!menu) return
    function outside(event: MouseEvent) {
      if (event.target instanceof Node && !menuElement.current?.contains(event.target)) setMenu(null)
    }
    function escape(event: KeyboardEvent) { if (event.key === 'Escape') setMenu(null) }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [menu])

  function showMenu(event: React.MouseEvent, tab: FreebillSheetTab) {
    if (!tab.sheet) return
    event.preventDefault()
    event.stopPropagation()
    actions.select(tab.key)
    setMenu({
      key: tab.key,
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - 140 - 8)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - 90 - 8)),
    })
  }

  function navigate(event: React.KeyboardEvent, index: number) {
    const items = view.tabs
    let next: number
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowUp': next = (index + items.length - 1) % items.length; break
      case 'ArrowRight':
      case 'ArrowDown': next = (index + 1) % items.length; break
      default: return
    }
    event.preventDefault()
    actions.select(items[next].key)
    list.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus({ preventScroll: true })
  }

  function scrollTabs(direction: number) {
    const track = list.current
    if (track) track.scrollBy({ left: direction * track.clientWidth, behavior: 'smooth' })
  }

  function configure(key: string) {
    setMenu(null)
    const workspace = controllers.get(key)
    if (workspace) workspace.controller.openSheetSettings()
    else actions.notifyLoading()
  }

  return <div className="freebill-sheet-tabs">
    <div ref={nav} className="freebill-sheet-nav" data-scrollable={scroll.overflow || undefined}>
      {scroll.overflow && <button type="button" className="freebill-sheet-nav-prev" aria-label="向左滚动工作表标签"
        disabled={!scroll.previous} onClick={() => scrollTabs(-1)} />}
      <div className="freebill-sheet-tablist" role="tablist" aria-label="工作表标签" ref={list} onScroll={measureScroll}>
        {view.tabs.map((tab, index) => <button key={tab.key} id={`${id}-${tab.key}`} type="button" role="tab"
          aria-selected={view.active === tab.key} aria-controls={`${id}-${tab.key}-pane`} tabIndex={view.active === tab.key ? 0 : -1}
          onClick={() => actions.select(tab.key)} onKeyDown={event => navigate(event, index)}
          onContextMenu={event => showMenu(event, tab)}>
          <span className="freebill-sheet-tab-label">{tab.label}</span>
        </button>)}
      </div>
      {scroll.overflow && <button type="button" className="freebill-sheet-nav-next" aria-label="向右滚动工作表标签"
        disabled={!scroll.next} onClick={() => scrollTabs(1)} />}
    </div>
    {view.tabs.map(tab => <div role="tabpanel" key={tab.key} id={`${id}-${tab.key}-pane`}
      aria-labelledby={`${id}-${tab.key}`} hidden={view.active !== tab.key}>
      {tab.key === 'records' && filter}
      {tab.workspace && <SheetWorkspace key={tab.workspaceKey} workspace={tab.workspace} account={account}
        keyName={tab.key} controllers={controllers} />}
      {!tab.workspace && tab === selected && <p className="freebill-sheet-empty" role="status">{emptyText}</p>}
    </div>)}
    {menu && <div ref={menuElement} className="freebill-sheet-tab-context-menu" style={{ left: menu.x, top: menu.y }}
      onContextMenu={event => { event.preventDefault(); event.stopPropagation() }}>
      <button type="button" className="sheet-tab-context-menu-item" onClick={() => configure(menu.key)}>设置表格</button>
      <button type="button" className="sheet-tab-context-menu-item" onClick={() => {
        const tab = view.tabs.find(item => item.key === menu.key)
        setMenu(null)
        if (tab?.sheet) actions.openWorkbook(tab.sheet)
      }}>打开完整工作簿</button>
    </div>}
  </div>
}
