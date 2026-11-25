import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { createNoteRepository } from '@/api/noteRepository'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import { WorkspaceCommands } from '@/components/editor-workspace/WorkspaceCommands'
import { WorkspaceTabs } from '@/components/editor-workspace/WorkspaceTabs'
import { dockWindowLayoutItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import type { DockTool } from '@/components/docking/dockLayout'
import type { NoteDetailPanelProps } from '@/features/notes/components/NoteDetailPanel'
import type { SharedNoteEditorHandle } from '@/features/notes/components/SharedNoteEditor'
import { createNoteWorkspaceState, NOTE_VIEW_CATALOG, noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs'
import type { ReactRouteServices } from '@/router/reactRoute'
import { markBootPerf } from '@/utils/bootPerf'
import { DiarySettingsPanel } from './DiarySettingsPanel'
import { connectDiaryWorkspaceLocation } from './diaryWorkspaceLocation'
import { createNoteDetailsState } from './noteDetailsState'
import { restoreDiarySettings, storeDiarySetting, type DiarySettings } from './diarySettings'
import { DeferredNoteView } from './DeferredNoteView'
import type { DiaryCalendarProps } from './DiaryCalendarView'
import type { CalendarContext } from './calendarControllerTypes'
import type { DiaryTimelineProps } from './DiaryTimelineView'
import type { DiaryListProps } from './DiaryListView'
import type { StarGraphControllerOptions } from './starGraphController'
import './diaryWorkspace.css'

markBootPerf('notes-center.module')

const tools: readonly DockTool[] = [
  { id: 'views', title: '打开视图', icon: 'view-grid', position: 'left' },
  { id: 'filters', title: '筛选', icon: 'filter', position: 'right' },
  { id: 'details', title: '节点正文', icon: 'document', position: 'right' },
  { id: 'node-tools', title: '节点工具', icon: 'wrench', position: 'right' },
  { id: 'diary-settings', title: '星图日记设置', icon: 'settings', position: 'right' },
]
const toolItems = tools.map(({ id, title }) => ({ id: `tool:${id}`, label: title }))
const subscribeIdle = () => () => {}
const loadCalendar = () => import('./DiaryCalendarView')
const loadTimeline = () => import('./DiaryTimelineView')
const loadGraph = () => import('./DiaryGraphView')
const loadList = () => import('./DiaryListView')
const loadDetails = () => import('@/features/notes/components/NoteDetailPanel').then(({ NoteDetailPanel }) => ({ default: NoteDetailPanel }))

export default function NotesCenter(services: ReactRouteServices) {
  const account = useSyncExternalStore(services.account.subscribe, services.account.getSnapshot)
  const owner = noteWorkspaceOwner(account.user?.id, account.token)
  return <DiaryWorkspace key={`${services.account.getGeneration()}:${owner}`} services={services} owner={owner} />
}

function DiaryWorkspace({ services, owner }: { services: ReactRouteServices; owner: string }) {
  const { account, route, navigation } = services
  const [workspace] = useState(() => createNoteWorkspaceState())
  const [details] = useState(() => createNoteDetailsState({ storageKey: `codeyun.notes.details-selection.v1:${owner}` }))
  const [dock] = useState(() => createWorkbenchDockState(`codeyun.notes-center.workspace.v2:${owner}`, tools, { right: 460 }))
  const { tabs, activeTabId } = useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)
  const { layout, request } = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  const { noteId, source } = useSyncExternalStore(details.subscribe, details.getSnapshot)
  const [settings, setSettings] = useState(() => restoreDiarySettings(owner))
  const [session, setSession] = useState<{
    calendar: CalendarContext
    notice: (notice: HtmlEditorNotice) => void
  }>()
  const [notification, setNotification] = useState<HtmlEditorNotice>()
  const visitedTabs = useRef(new Set<string>())
  const [filterTarget, setFilterTarget] = useState<HTMLDivElement | null>(null)
  const [titleTarget, setTitleTarget] = useState<HTMLDivElement | null>(null)
  const [actionsTarget, setActionsTarget] = useState<HTMLDivElement | null>(null)
  const [bodyTarget, setBodyTarget] = useState<HTMLDivElement | null>(null)
  const [utilitiesTarget, setUtilitiesTarget] = useState<HTMLDivElement | null>(null)
  const [detailsContainer] = useState(() => {
    const container = document.createElement('div')
    container.style.display = 'contents'
    return container
  })
  const staging = useRef<HTMLDivElement>(null)
  const editor = useRef<SharedNoteEditorHandle>(null)
  const location = useRef<ReturnType<typeof connectDiaryWorkspaceLocation> | null>(null)
  const latest = useRef({ path: route.fullPath, settings })
  latest.current = { path: route.fullPath, settings }

  useLayoutEffect(() => {
    (bodyTarget ?? staging.current)?.append(detailsContainer)
  }, [bodyTarget, detailsContainer])

  useLayoutEffect(() => {
    const lifetime = new AbortController()
    const { signal } = lifetime
    const generation = account.getGeneration()
    const routeState = connectDiaryWorkspaceLocation(workspace, navigation, owner, latest.current.path, window.location.origin)
    location.current = routeState
    let noticeTimer: number | undefined
    const notice = (value: HtmlEditorNotice) => {
      if (signal.aborted) return
      setNotification(value)
      window.clearTimeout(noticeTimer)
      noticeTimer = window.setTimeout(() => setNotification(undefined), 3000)
    }
    const repository = createNoteRepository({ onError: message => notice({ kind: 'error', message }) })
    repository.bindWorkspace(workspace)
    const stopOpen = details.onOpen(exclusive => dock.open('details', exclusive))
    details.activate(workspace.getSnapshot().activeTabId, false)
    const stopWorkspace = workspace.subscribe(() => details.activate(workspace.getSnapshot().activeTabId))
    const stopDetail = details.subscribe(() => {
      const selectedId = details.getSnapshot().noteId
      if (selectedId) void repository.fetchNoteDetail(selectedId, { silent: true })
    })
    const dispose = () => {
      if (signal.aborted) return
      editor.current?.dispose()
      lifetime.abort()
      window.clearTimeout(noticeTimer)
      stopDetail()
      stopWorkspace()
      stopOpen()
      repository.dispose()
      routeState.dispose()
      if (location.current === routeState) location.current = null
    }
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) dispose() })
    setSession({ calendar: { account, navigation, currentPath: routeState.getPath, repository, details, signal, notice }, notice })
    return () => { unsubscribe(); dispose() }
  }, [account, details, dock, navigation, owner, workspace])

  const ready = Boolean(session)
  const repository = session?.calendar.repository
  const cachedNote = useSyncExternalStore(repository?.subscribeTabData ?? subscribeIdle,
    () => noteId ? repository?.getNoteSnapshot(noteId) : undefined)
  useEffect(() => location.current?.setPath(route.fullPath), [route.fullPath])

  useLayoutEffect(() => {
    visitedTabs.current = new Set(tabs.filter(tab => tab.id === activeTabId || visitedTabs.current.has(tab.id)).map(tab => tab.id))
  }, [tabs, activeTabId])

  function update<K extends keyof DiarySettings>(field: K, value: DiarySettings[K]) {
    const next = { ...latest.current.settings, [field]: value }
    latest.current.settings = next
    setSettings(next)
    storeDiarySetting(owner, field, value)
  }
  const menus: WorkspaceMenuItem[] = [
    { id: 'diary', label: '日记', children: [{ id: 'trash', label: '回收站' }] },
    { id: 'views', label: '视图', children: NOTE_VIEW_CATALOG.map(view => ({ id: `view:${view.id}`, label: view.label, disabled: !ready })) },
    { id: 'window', label: '窗口', disabled: !ready, children: [...toolItems, ...dockWindowLayoutItems(layout)] },
  ]
  function select(id: string) {
    if (id === 'trash') navigation.push('/notes/trash')
    else if (ready && id.startsWith('view:')) workspace.activate(id.slice(5))
    else if (ready && id.startsWith('tool:')) dock.open(id.slice(5))
    else if (ready) executeDockWindowCommand(dock, id)
  }

  function renderTool(id: string) {
    if (id === 'views') return <nav className="view-launcher" aria-label="打开视图">
      {NOTE_VIEW_CATALOG.map(view => <button key={view.id} type="button" onClick={() => workspace.activate(view.id)}>{view.label}</button>)}
    </nav>
    if (id === 'filters') return <>
      {!activeTabId ? <p className="tool-hint">打开视图后可在这里调整筛选。</p>
        : activeTabId === 'timeline' && <p className="tool-hint">时间轴范围、密度和分组可在视图工具栏调整。</p>}
      <div ref={setFilterTarget} className="calendar-filter-tool" />
    </>
    if (id === 'diary-settings') return <DiarySettingsPanel settings={settings} update={update} />
    return <>
      {id === 'details' ? <div ref={setBodyTarget} className="detail-body-target" />
        : <div ref={setUtilitiesTarget} className="node-utilities-target" />}
      {!noteId && <p className="detail-module-state">请选择一个节点</p>}
    </>
  }

  return <section className="notes-center" aria-label="星图日记">
    <WorkspaceCommands items={menus} select={select} />
    {notification && <div className="diary-notice" data-kind={notification.kind}
      role={notification.kind === 'error' ? 'alert' : 'status'}>{notification.message}</div>}
    <div className="notes-center-content">
      <WorkbenchDock layout={layout} request={request} tools={tools} actions={dock} renderTool={renderTool}
        renderTitle={id => id === 'details' && <><div ref={setTitleTarget} className="detail-title-target" />
          <span className="detail-title-fallback">{cachedNote?.title || '节点正文'}</span></>}
        renderActions={id => id === 'details' && <div ref={setActionsTarget} className="detail-actions-target" />}
        header={ready && <WorkspaceTabs tabs={tabs} active={activeTabId} label="日记视图"
          activate={workspace.activate} close={workspace.close} move={workspace.move} />}>
        {session && tabs.filter(tab => tab.id === activeTabId || visitedTabs.current.has(tab.id)).map(tab => {
          const active = tab.id === activeTabId
          const { repository, signal } = session.calendar
          const { notice } = session
          const token = account.getSnapshot().token
          let view: React.ReactNode
          if (tab.type === 'calendar') {
            view = <DeferredNoteView<DiaryCalendarProps> load={loadCalendar} label="日历视图" viewProps={{
              context: session.calendar, active, settings, filterTarget,
            }} />
          } else if (tab.type === 'list') {
            view = <DeferredNoteView<DiaryListProps> load={loadList} label="列表视图" viewProps={{
              details, repository, owner, token, active, filterTarget, workspaceSignal: signal, notice,
            }} />
          } else if (tab.type === 'timeline') {
            view = <div className="diary-timeline-outlet"><DeferredNoteView<DiaryTimelineProps> load={loadTimeline}
              label="时间轴视图" viewProps={{ tabId: tab.id, details, signal, repository }} /></div>
          } else {
            view = <DeferredNoteView<StarGraphControllerOptions> load={loadGraph} label={tab.label} viewProps={{
              tabId: tab.id, targetNoteId: tab.data?.noteId,
              graphMode: tab.type === 'planet' ? tab.data?.mode ?? 'planetary' : 'global',
              active, filterTarget, workspaceSignal: signal, repository, details, notice, owner, token,
            }} />
          }
          return <div key={tab.id} className="notes-view" role="tabpanel" aria-label={tab.label} hidden={!active}>{view}</div>
        })}
        {ready && !tabs.length && <div className="empty-workspace">
          <span>暂无打开的视图</span><button type="button" onClick={() => dock.open('views')}>打开视图</button>
        </div>}
      </WorkbenchDock>
    </div>
    <div ref={staging} hidden />
    {session && noteId && (bodyTarget || utilitiesTarget) && createPortal(
      <DeferredNoteView<NoteDetailPanelProps> key={`${activeTabId}:${noteId}`} load={loadDetails} label="正文" viewProps={{
        noteId, account, store: session.calendar.repository, cachedNote, editorRef: editor,
        headerTargets: { title: titleTarget, actions: actionsTarget }, toolTargets: { utilities: utilitiesTarget },
        documentHref: id => navigation.resolve(`/doc/${encodeURIComponent(id)}`),
        onUpdate: note => source?.update?.(note), onCreate: note => source?.create?.(note), onDelete: id => source?.remove?.(id),
        notice: session.notice,
      }} />, detailsContainer)}
  </section>
}
