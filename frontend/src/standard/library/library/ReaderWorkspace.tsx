import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, useId } from 'react'
import { createPortal } from 'react-dom'
import { ReaderSettingsPanel } from '../../../features/reader/ReaderSettingsPanel'
import api from '@/api'
import { readerThemeState } from '@/features/reader/readerThemeState'
import { dockWindowLayoutItems, executeDockWindowCommand } from '@/components/editor-workspace/workspaceMenu'
import { resolveUiPresentation } from '@/router/uiPresentation'
import type { ReactRouteServices } from '@/router/reactRoute'
import { readerChapterTarget, readerLocation, readerTarget } from './bookReaderRoute'
import { createReaderImmersion, type ReaderImmersion } from './readerImmersion'
import { createReaderWorkspace, type ReaderWorkspaceController } from './createReaderWorkspace'
import { readerTabKey, type ReaderTab } from './readerWorkspaceState'
import { ReaderWorkspaceMenu } from './ReaderWorkspaceMenu'
import { ReaderContextMenu } from './ReaderContextMenu'
import { ReaderTabs, readerViews, useReaderTabLimit } from './ReaderTabs'
import { readerContextMenuRequest, type ReaderContextMenuActions, type ReaderContextMenuRequest } from './readerMenuRequest'
import { ReaderStatus } from './ReaderStatus'
import { BookshelfSurface, NativeDocumentSurface, ReaderDockPlaceholder, type NativeReaderSurface } from './ReaderSurfaces'
import { readerLocationHref, type ReaderContent, type ReaderDockMount, type ReaderSnapshot } from './readerWorkspaceView'
import type { ReaderDockTargets } from './ReaderDockLayout'
import '@/directives/contextMenu.css'
import './readerWorkspace.css'

type Props = ReactRouteServices & { library?: boolean }
const IDLE_TIMEOUT = 30 * 60 * 1000

function useRetainedReaders(owner: number | string, snapshot: ReaderSnapshot, ready: boolean) {
  const cache = useRef(new Map<string, number | null>())
  const lastOwner = useRef(owner)
  const [mounted, setMounted] = useState<{ owner: string | number; keys: ReadonlySet<string> }>({ owner, keys: new Set() })
  useLayoutEffect(() => {
    const retained = cache.current
    if (lastOwner.current !== owner) {
      retained.clear()
      lastOwner.current = owner
    }
    const existing = new Set(snapshot.tabs.map(readerTabKey))
    for (const [key, idleSince] of retained) {
      if (!existing.has(key)) retained.delete(key)
      else if (key !== snapshot.active && idleSince === null) retained.set(key, Date.now())
    }
    if (ready && existing.has(snapshot.active)) retained.set(snapshot.active, null)
    setMounted({ owner, keys: new Set(retained.keys()) })
  }, [owner, snapshot.tabs, snapshot.active, ready])
  useEffect(() => {
    const timer = setInterval(() => {
      const now = Date.now()
      const retained = cache.current
      const previousSize = retained.size
      for (const [key, idleSince] of retained) {
        if (idleSince !== null && now - idleSince >= IDLE_TIMEOUT) retained.delete(key)
      }
      if (previousSize !== retained.size) setMounted({ owner: lastOwner.current, keys: new Set(retained.keys()) })
    }, 60_000)
    return () => clearInterval(timer)
  }, [])
  return mounted.owner === owner ? mounted.keys : emptyReaders
}

const emptyReaders: ReadonlySet<string> = new Set()

function useReaderAddress(content: ReaderContent, snapshot: ReaderSnapshot, { account, route, navigation, library }: Props) {
  const [retry, setRetry] = useState(0)
  const [error, setError] = useState('')
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const { id, view, bookshelf, mode, pageSize } = route.query
  // entry and chapter address the mounted content. They do not reopen the book.
  const request = useMemo(() => ({ id, view, bookshelf, mode, pageSize, retry, generation }), [id, view, bookshelf, mode, pageSize, retry, generation])
  const [settled, setSettled] = useState<typeof request | null>(null)
  const workspace = content.workspace
  useEffect(() => {
    const controller = new AbortController()
    const owner = workspace.getSnapshot().owner
    const isCurrent = () => !controller.signal.aborted && request.generation === account.getGeneration()
    setError('')
    async function apply() {
      try {
        const resourceId = readerTarget(request)
        if (request.id !== undefined && !resourceId) throw new Error('invalid resource id')
        if (resourceId) {
          const { data: tab } = await api.get<ReaderTab>(`/reader-workspace/resources/${resourceId}`, { signal: controller.signal })
          if (!isCurrent() || (owner !== 'pending' && owner !== workspace.getSnapshot().owner)) return
          const size = Number(request.pageSize)
          tab.bookshelfId = typeof request.bookshelf === 'string' ? request.bookshelf : ''
          tab.readingMode = request.mode === 'paginated' ? 'paginated' : 'scroll'
          tab.pageSize = Number.isInteger(size) && size >= 200 && size <= 20000 ? size : 1600
          const latest = workspace.getSnapshot()
          const key = readerTabKey(tab)
          const open = latest.state.tabs.find(item => readerTabKey(item) === key)
          const skillScopeChanged = tab.kind === 'skill' && open?.bookshelfId !== tab.bookshelfId
          if (latest.shelfActive || latest.state.active !== key || skillScopeChanged) await workspace.open(tab)
        } else {
          if (isCurrent() && request.view === 'bookshelf') workspace.openShelf()
        }
      } catch {
        if (isCurrent()) setError('无法打开这本书，请检查编号和访问权限。')
      } finally {
        if (isCurrent()) setSettled(request)
      }
    }
    void apply()
    return () => controller.abort()
  }, [account, content, request, workspace])

  const tab = snapshot.tabs.find(item => readerTabKey(item) === snapshot.active)
  useEffect(() => {
    if (settled !== request || error) return
    if (!snapshot.shelfActive && tab && tab.kind !== 'pdf' && !tab.publicId) return
    const chapter = readerChapterTarget(route.query, tab?.publicId)
    const sameBook = readerTarget(route.query) === (tab?.publicId ?? (tab?.kind === 'pdf' ? Number(tab.id) : undefined))
    const location = snapshot.shelfActive ? { name: 'ReaderWorkspace', query: { view: 'bookshelf' } } : readerLocation(tab, {
      ...(chapter ? { chapter } : {}),
      ...(sameBook ? { reading: route.query.reading, entry: route.query.entry } : {}),
    })
    const target = content.resolve({
      ...location, name: library ? 'PdfDocumentLibrary' : location.name,
      query: { ...location.query, ui: library && route.query.reading === 'structured' && route.query.ui === '0' ? '2' : route.query.ui },
      hash: route.hash,
    })
    if (target !== route.fullPath) navigation.replace(target)
  }, [content, snapshot.shelfActive, tab, route, navigation, library, request, settled, error])
  return { tab, error, retry: () => setRetry(value => value + 1), waiting: settled === null && id !== undefined && !error }
}

type ImmersionSnapshot = ReturnType<ReaderImmersion['getSnapshot']>

function ImmersionControls({ immersion, view, pageControls }: {
  immersion: ReaderImmersion; view: ImmersionSnapshot; pageControls: boolean
}) {
  const menuId = useId()
  const { controlsExpanded, turn, status, layout } = view
  const label = controlsExpanded ? '收起阅读菜单' : '展开阅读菜单'
  return <>
    <button type="button" className="immersion-handle" aria-expanded={controlsExpanded} aria-controls={menuId}
      aria-label={label} title={label} onClick={() => immersion.setControls(!controlsExpanded)}>
      <span aria-hidden="true">{controlsExpanded ? '›' : '‹'}</span><span>阅读</span>
    </button>
    <div hidden={!controlsExpanded} id={menuId} className="immersion-controls" role="toolbar" aria-label="沉浸式阅读">
      {pageControls && turn && <>
        <div className="immersion-control-row">
          <button type="button" aria-label="上一页" onClick={() => turn(-1)}>‹</button>
          <span className="immersion-page-status" aria-live="polite">{status}</span>
          <button type="button" aria-label="下一页" onClick={() => turn(1)}>›</button>
        </div>
        <div className="immersion-control-row">
          <button type="button" aria-pressed={layout === 'single'} onClick={() => immersion.setLayout('single')}>单页</button>
          <button type="button" aria-pressed={layout === 'double'} title="宽屏并排显示两页；窄屏自动显示单页"
            onClick={() => immersion.setLayout('double')}>双页</button>
        </div>
      </>}
      <button type="button" onClick={() => { void immersion.exit() }}>退出全屏 <kbd>Esc</kbd></button>
    </div>
  </>
}

function WorkspaceView({ workspace, services, immersion, view, theme }: {
  workspace: ReaderWorkspaceController
  services: Props
  immersion: ReaderImmersion
  view: ImmersionSnapshot
  theme: ReaderSnapshot['theme']
}) {
  const { route, library } = services
  const { owner, state, ...functionalTabs } = useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)
  const dock = useSyncExternalStore(workspace.dock.subscribe, workspace.dock.getSnapshot)
  const snapshot = useMemo<ReaderSnapshot>(() => ({
    ...functionalTabs, tabs: state.tabs, active: state.active, theme, windowItems: dockWindowLayoutItems(dock.layout),
  }), [functionalTabs.shelfOpen, functionalTabs.shelfActive, functionalTabs.settingsOpen, functionalTabs.settingsActive,
    state.tabs, state.active, theme, dock.layout])
  const content = useMemo<ReaderContent>(() => ({
    workspace, resolve: readerLocationHref, setTheme: readerThemeState.set,
    windowCommand: id => executeDockWindowCommand(workspace.dock, id),
  }), [workspace])
  const views = useMemo(() => readerViews(snapshot), [snapshot.tabs, snapshot.shelfOpen, snapshot.shelfActive, snapshot.settingsOpen, snapshot.settingsActive, snapshot.active])
  const { showWorkbench } = resolveUiPresentation(route.query, { supportsContentOnly: true, defaultUi: library ? 2 : 1 })
  const { tab, error, retry, waiting } = useReaderAddress(content, snapshot, services)
  const ready = !waiting && owner !== 'pending'
  const mounted = useRetainedReaders(owner, snapshot, ready)
  const [shelfOwner, setShelfOwner] = useState<number | string>()
  const [targets, setTargets] = useState<ReaderDockMount | null>(null)
  const [menu, setMenu] = useState<ReaderContextMenuRequest | null>(null)
  const [notice, setNotice] = useState<{ kind: 'error' | 'info'; message: string } | null>(null)
  const noticeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const retainedShelf = ready && snapshot.shelfOpen && (snapshot.shelfActive || shelfOwner === owner)

  const register = useCallback((targets: ReaderDockTargets, fontSize?: number, onFontSize = (_value: number) => {}) => {
    setTargets({ ...targets, fontSize, onFontSize })
    return () => setTargets(current => current?.shelf === targets.shelf ? null : current)
  }, [])
  const contextMenu = useCallback((event: MouseEvent, read: () => ReaderContextMenuActions) => {
    const request = readerContextMenuRequest(event, read)
    if (request) setMenu(request)
  }, [])
  const closeContextMenu = useCallback(() => {
    setMenu(null)
  }, [])
  const notify: NativeReaderSurface['notify'] = useCallback((kind, message) => {
    clearTimeout(noticeTimer.current)
    setNotice({ kind, message })
    noticeTimer.current = setTimeout(() => setNotice(null), 3500)
  }, [])
  useLayoutEffect(() => {
    if (ready && snapshot.shelfActive) setShelfOwner(owner)
  }, [ready, snapshot.shelfActive, owner])
  useLayoutEffect(() => {
    closeContextMenu()
    setNotice(null)
    return () => clearTimeout(noticeTimer.current)
  }, [owner, snapshot.active, closeContextMenu])
  useReaderTabLimit(content, views)

  const title = snapshot.shelfActive ? '书架' : tab?.title || '图书馆'
  useLayoutEffect(() => { document.title = `${title} · CodeYun` }, [title, route.fullPath])
  const surface: NativeReaderSurface = {
    workspace, dock, immersion, view, services, contentOnly: !showWorkbench || view.active,
    shelfActive: ready && snapshot.shelfActive, settingsActive: ready && snapshot.settingsActive,
    themeClass: `is-reader-theme-${theme}`, register, contextMenu, notify,
  }

  return <>
    {error && <div role="alert">{error} <button type="button" onClick={retry}>重试</button></div>}
    <ReaderWorkspaceMenu content={content} snapshot={snapshot} hidden={!showWorkbench || view.active} enterImmersion={immersion.enter} />
    {targets?.header && createPortal(<ReaderTabs {...views} content={content} visible={showWorkbench && !view.active} />, targets.header)}
    {targets?.settings && createPortal(<ReaderSettingsPanel theme={theme} onTheme={content.setTheme}
      fontSize={targets.fontSize} onFontSize={targets.onFontSize} />, targets.settings)}
    {menu && <ReaderContextMenu request={menu} actions={menu.readActions()} theme={theme} onTheme={content.setTheme} onClose={closeContextMenu} />}
    {notice && <div className="reader-workspace-notice" role={notice.kind === 'error' ? 'alert' : 'status'}>{notice.message}</div>}
    {view.active && <ImmersionControls immersion={immersion} view={view} pageControls={tab?.kind !== 'skill'} />}
    <div className="reader-content-host">
      {(!ready || !tab) && <ReaderDockPlaceholder surface={surface}>
        {!ready ? <ReaderStatus message="正在加载阅读器…" /> : <>
          <button className="empty-open-shelf" type="button" onClick={workspace.openShelf}>打开书架</button>
          <div className="workspace-empty">打开书架，选择一本书开始阅读。</div>
        </>}
      </ReaderDockPlaceholder>}
      {ready && snapshot.tabs.filter(item => mounted.has(readerTabKey(item))).map(item => {
        const key = readerTabKey(item)
        return <NativeDocumentSurface key={`${owner}:${key}`} tab={item} active={key === snapshot.active} owner={owner} surface={surface} />
      })}
      {retainedShelf && <BookshelfSurface key={owner} surface={surface} target={targets?.shelf ?? null} />}
    </div>
  </>
}

export function ReaderWorkspace(services: Props) {
  const root = useRef<HTMLDivElement>(null)
  const [workspace, setWorkspace] = useState<ReaderWorkspaceController | null>(null)
  const [immersion] = useState(() => createReaderImmersion(() => root.current))
  const theme = useSyncExternalStore(readerThemeState.subscribe, readerThemeState.getSnapshot)
  const view = useSyncExternalStore(immersion.subscribe, immersion.getSnapshot)
  const { account, library } = services
  useLayoutEffect(() => {
    immersion.mount()
    const element = root.current
    element?.addEventListener('pointerdown', immersion.dismiss, true)
    return () => { element?.removeEventListener('pointerdown', immersion.dismiss, true); immersion.dispose() }
  }, [immersion])
  useLayoutEffect(() => {
    const element = root.current
    if (!workspace || !element) return
    function wheel(event: WheelEvent) {
      const state = workspace?.getSnapshot().state
      const kind = state?.tabs.find(tab => readerTabKey(tab) === state.active)?.kind
      if (kind === 'pdf' || kind === 'ebook') immersion.wheel(event)
    }
    element.addEventListener('wheel', wheel, { capture: true, passive: false })
    return () => element.removeEventListener('wheel', wheel, true)
  }, [workspace, immersion])
  useLayoutEffect(() => {
    const next = createReaderWorkspace(account)
    if (library) next.enterLibrary()
    setWorkspace(next)
    return next.dispose
  }, [account, library])

  return <div ref={root} className={`reader-immersion-root library-reader-theme-dialog react-reader-workspace is-reader-theme-${theme}${view.active ? ' is-immersive' : ''}${view.controlsExpanded ? ' controls-expanded' : ''}`}>
    <div className="book-reader-page reader-workspace">
      {workspace ? <WorkspaceView workspace={workspace} services={services} immersion={immersion} view={view} theme={theme} />
        : <div className="workspace-empty" role="status">正在加载阅读器…</div>}
    </div>
  </div>
}
