import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import { WorkspaceCommands } from '@/components/editor-workspace/WorkspaceCommands'
import { WorkspaceTabs } from '@/components/editor-workspace/WorkspaceTabs'
import { dockWindowLayoutItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import type { DockTool } from '@/components/docking/dockLayout'
import { noteKey } from '@/api/noteModel'
import type { NoteDetailPanelProps } from '@/features/notes/components/NoteDetailPanel'
import type { SharedNoteEditorHandle } from '@/features/notes/components/SharedNoteEditor'
import { createNoteWorkspaceState, NOTE_VIEW_CATALOG, noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs'
import type { ReactRouteServices } from '@/router/reactRoute'
import { markBootPerf } from '@/utils/bootPerf'
import { DiarySettingsPanel } from './DiarySettingsPanel'
import { connectDiaryWorkspaceLocation } from './diaryWorkspaceLocation'
import { createNoteDetailsState } from './noteDetailsState'
import { restoreDiarySettings, storeDiarySetting, type DiarySettings } from './diarySettings'
import type { DiaryContent, DiaryContentState } from './mountDiaryContent'
import type { DiaryTimelineProps } from './DiaryTimelineView'
import type { DiaryListProps } from './DiaryListView'
import type { StarGraphViewState } from './starGraphOutlet'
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
const loadTimeline = () => import('./DiaryTimelineView')
const loadGraph = () => import('./StarGraphCanvas')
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
  const [attempt, retry] = useState(0)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [state, setState] = useState<DiaryContentState>()
  const [visitedList, setVisitedList] = useState(false)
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
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<DiaryContent | null>(null)
  const location = useRef<ReturnType<typeof connectDiaryWorkspaceLocation> | null>(null)
  const latest = useRef({ path: route.fullPath, settings, filterTarget })
  latest.current = { path: route.fullPath, settings, filterTarget }

  useLayoutEffect(() => {
    (bodyTarget ?? staging.current)?.append(detailsContainer)
  }, [bodyTarget, detailsContainer])

  useLayoutEffect(() => {
    const target = host.current
    if (!target) return
    const lifetime = new AbortController()
    const { signal } = lifetime
    let content: DiaryContent | undefined
    const generation = account.getGeneration()
    const routeState = connectDiaryWorkspaceLocation(workspace, navigation, owner, latest.current.path, window.location.origin)
    location.current = routeState
    const dispose = () => {
      editor.current?.dispose()
      lifetime.abort()
      routeState.dispose()
      if (location.current === routeState) location.current = null
      content?.unmount()
      content = undefined
      mounted.current = null
    }
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) dispose() })
    setReady(false)
    setError('')
    void import('./mountDiaryContent').then(async ({ mountDiaryContent }) => {
      signal.throwIfAborted()
      const initial = latest.current
      content = await mountDiaryContent(target, account, navigation, owner, workspace, details,
        exclusive => dock.open('details', exclusive), routeState.getPath, initial.settings, signal,
        snapshot => { if (!signal.aborted) setState(snapshot) })
      if (signal.aborted) { content.unmount(); return }
      mounted.current = content
      content.setSettings(latest.current.settings)
      content.setFilterTarget(latest.current.filterTarget)
      setReady(true)
    }).catch(reason => { if (!signal.aborted) setError(errorMessage(reason)) })
    return () => { unsubscribe(); dispose() }
  }, [account, attempt, details, dock, navigation, owner, workspace])

  useEffect(() => location.current?.setPath(route.fullPath), [route.fullPath])
  useLayoutEffect(() => mounted.current?.setFilterTarget(filterTarget), [filterTarget])
  const listOpen = tabs.some(tab => tab.id === 'list')
  const listActive = activeTabId === 'list'
  useLayoutEffect(() => { setVisitedList(previous => listOpen && (previous || listActive)) }, [listOpen, listActive])

  function update<K extends keyof DiarySettings>(field: K, value: DiarySettings[K]) {
    const next = { ...latest.current.settings, [field]: value }
    latest.current.settings = next
    setSettings(next)
    storeDiarySetting(owner, field, value)
    mounted.current?.setSettings(next)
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

  const cachedNote = noteKey(state?.cachedNote?.id) === noteId ? state?.cachedNote : undefined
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
    {error ? <p role="alert">加载日记视图失败：{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : !ready && <p role="status">正在加载日记视图…</p>}
    <div className="notes-center-content">
      <WorkbenchDock layout={layout} request={request} tools={tools} actions={dock} renderTool={renderTool}
        renderTitle={id => id === 'details' && <><div ref={setTitleTarget} className="detail-title-target" />
          <span className="detail-title-fallback">{cachedNote?.title || '节点正文'}</span></>}
        renderActions={id => id === 'details' && <div ref={setActionsTarget} className="detail-actions-target" />}
        header={ready && <WorkspaceTabs tabs={tabs} active={activeTabId} label="日记视图"
          activate={workspace.activate} close={workspace.close} move={workspace.move} />}>
        <div ref={host} className="notes-center-views" hidden={listActive} />
        {ready && state && listOpen && (listActive || visitedList) && <div className="notes-view" role="tabpanel" aria-label="列表" hidden={!listActive}>
          <DeferredDiaryView<DiaryListProps> load={loadList} label="列表视图" viewProps={{
            details, repository: state.repository, owner, token: account.getSnapshot().token, notes: state.listNotes,
            active: listActive, filterTarget, workspaceSignal: state.signal, notice: state.notice,
          }} />
        </div>}
        {ready && !tabs.length && <div className="empty-workspace">
          <span>暂无打开的视图</span><button type="button" onClick={() => dock.open('views')}>打开视图</button>
        </div>}
      </WorkbenchDock>
    </div>
    <div ref={staging} hidden />
    {ready && state && noteId && (bodyTarget || utilitiesTarget) && createPortal(
      <DeferredDiaryView<NoteDetailPanelProps> key={`${activeTabId}:${noteId}`} load={loadDetails} label="正文" viewProps={{
        noteId, account, store: state.repository, cachedNote, editorRef: editor,
        headerTargets: { title: titleTarget, actions: actionsTarget }, toolTargets: { utilities: utilitiesTarget },
        documentHref: id => navigation.resolve(`/doc/${encodeURIComponent(id)}`),
        onUpdate: note => source?.update?.(note), onCreate: note => source?.create?.(note), onDelete: id => source?.remove?.(id),
        notice: state.notice,
      }} />, detailsContainer)}
    {ready && state && [...state.timelines].map(([id, { props, target }]) =>
      createPortal(<DeferredDiaryView<DiaryTimelineProps> load={loadTimeline} label="时间轴视图" viewProps={props} />, target, id))}
    {ready && state && [...state.graphs].map(([id, { view, target }]) =>
      createPortal(<DeferredDiaryView<{ view: StarGraphViewState }> load={loadGraph} label="星系视图" viewProps={{ view }} />, target, id))}
  </section>
}

function DeferredDiaryView<Props extends object>({ load, label, viewProps }: {
  load: () => Promise<{ default: React.ComponentType<Props> }>
  label: string
  viewProps: Props
}) {
  const [View, setView] = useState<React.ComponentType<Props>>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let active = true
    const timer = window.setTimeout(() => setFailed(true), 30_000)
    void load().then(({ default: view }) => {
      if (active) setView(() => view)
    }).catch(() => { if (active) setFailed(true) }).finally(() => window.clearTimeout(timer))
    return () => { active = false; window.clearTimeout(timer) }
  }, [load])
  if (View) return <View {...viewProps} />
  return failed ? <div className="detail-module-state" role="alert">{label}加载失败 <button type="button" onClick={() => window.location.reload()}>重新加载</button></div>
    : <div className="detail-module-state" role="status">正在加载{label}…</div>
}
