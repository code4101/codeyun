import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, useId } from 'react'
import { createPortal } from 'react-dom'
import { ReaderSettingsPanel } from '../../../features/reader/ReaderSettingsPanel'
import api from '@/api'
import { resolveUiPresentation } from '@/router/uiPresentation'
import type { ReactRouteServices } from '@/router/reactRoute'
import { readerChapterTarget, readerLocation, readerTarget } from './bookReaderRoute'
import { recoverReaderModuleLoad } from './readerModuleRecovery'
import { createReaderImmersion, type ReaderImmersion } from './readerImmersion'
import { createReaderWorkspace } from './createReaderWorkspace'
import { readerTabKey, type ReaderTab } from './readerWorkspaceState'
import { ReaderWorkspaceMenu } from './ReaderWorkspaceMenu'
import { ReaderContextMenu } from './ReaderContextMenu'
import { ReaderTabs, readerViews, useReaderTabLimit } from './ReaderTabs'
import type { ReaderContent, ReaderSnapshot } from './mountReaderContent'
import './readerWorkspace.css'

type Props = ReactRouteServices & { library?: boolean }
const IDLE_TIMEOUT = 30 * 60 * 1000

function useRetainedReaders(content: ReaderContent, snapshot: ReaderSnapshot) {
  const cache = useRef(new Map<string, number | null>())
  const owner = useRef(snapshot.owner)
  useLayoutEffect(() => {
    const retained = cache.current
    if (owner.current !== snapshot.owner) {
      retained.clear()
      owner.current = snapshot.owner
    }
    const existing = new Set(snapshot.tabs.map(readerTabKey))
    for (const [key, idleSince] of retained) {
      if (!existing.has(key)) retained.delete(key)
      else if (key !== snapshot.active && idleSince === null) retained.set(key, Date.now())
    }
    if (existing.has(snapshot.active)) retained.set(snapshot.active, null)
    content.setMounted(new Set(retained.keys()))
  }, [content, snapshot.owner, snapshot.tabs, snapshot.active])
  useEffect(() => {
    const timer = setInterval(() => {
      const now = Date.now()
      const retained = cache.current
      const previousSize = retained.size
      for (const [key, idleSince] of retained) {
        if (idleSince !== null && now - idleSince >= IDLE_TIMEOUT) retained.delete(key)
      }
      if (previousSize !== retained.size) content.setMounted(new Set(retained.keys()))
    }, 60_000)
    return () => clearInterval(timer)
  }, [content])
}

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
    const owner = content.getSnapshot().owner
    const isCurrent = () => !controller.signal.aborted && request.generation === account.getGeneration()
    setError('')
    async function apply() {
      try {
        const resourceId = readerTarget(request)
        if (request.id !== undefined && !resourceId) throw new Error('invalid resource id')
        if (resourceId) {
          const { data: tab } = await api.get<ReaderTab>(`/reader-workspace/resources/${resourceId}`, { signal: controller.signal })
          if (!isCurrent() || (owner !== 'pending' && owner !== content.getSnapshot().owner)) return
          const size = Number(request.pageSize)
          tab.bookshelfId = typeof request.bookshelf === 'string' ? request.bookshelf : ''
          tab.readingMode = request.mode === 'paginated' ? 'paginated' : 'scroll'
          tab.pageSize = Number.isInteger(size) && size >= 200 && size <= 20000 ? size : 1600
          const latest = workspace.getSnapshot()
          if (latest.shelfActive || latest.state.active !== readerTabKey(tab)) await workspace.open(tab)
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
  return { tab, error, retry: () => setRetry(value => value + 1) }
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

function WorkspaceChrome({ content, snapshot, services, immersion, view }: {
  content: ReaderContent; snapshot: ReaderSnapshot; services: Props; immersion: ReaderImmersion; view: ImmersionSnapshot
}) {
  const { route, library } = services
  const views = useMemo(() => readerViews(snapshot), [snapshot.tabs, snapshot.shelfOpen, snapshot.shelfActive, snapshot.settingsOpen, snapshot.settingsActive, snapshot.active])
  const { showWorkbench } = resolveUiPresentation(route.query, { supportsContentOnly: true, defaultUi: library ? 2 : 1 })
  useLayoutEffect(() => { void content.syncRoute(route.fullPath) }, [content, route.fullPath])
  const { tab, error, retry } = useReaderAddress(content, snapshot, services)
  useRetainedReaders(content, snapshot)
  useReaderTabLimit(content, views)
  const title = snapshot.shelfActive ? '书架' : tab?.title || '图书馆'
  useLayoutEffect(() => { document.title = `${title} · CodeYun` }, [title, route.fullPath])
  return <>
    {error && <div role="alert">{error} <button type="button" onClick={retry}>重试</button></div>}
    <ReaderWorkspaceMenu content={content} snapshot={snapshot} hidden={!showWorkbench || view.active} enterImmersion={immersion.enter} />
    {snapshot.header && createPortal(<ReaderTabs {...views} content={content} visible={showWorkbench && !view.active} />, snapshot.header)}
    {snapshot.settings && createPortal(<ReaderSettingsPanel theme={snapshot.theme} onTheme={content.setTheme}
      fontSize={snapshot.settings.fontSize} onFontSize={snapshot.settings.onFontSize} />, snapshot.settings.element)}
    {snapshot.contextMenu && <ReaderContextMenu {...snapshot.contextMenu} theme={snapshot.theme}
      onTheme={content.setTheme} onClose={content.closeContextMenu} />}
    {view.active && <ImmersionControls immersion={immersion} view={view} pageControls={tab?.kind !== 'skill'} />}
  </>
}

const noSnapshot = () => null
const noSubscription = () => () => {}

export function ReaderWorkspace(services: Props) {
  const root = useRef<HTMLDivElement>(null)
  const host = useRef<HTMLDivElement>(null)
  const latestServices = useRef(services)
  latestServices.current = services
  const [content, setContent] = useState<ReaderContent | null>(null)
  const [error, setError] = useState(false)
  const [immersion] = useState(() => createReaderImmersion(() => root.current))
  const snapshot = useSyncExternalStore(content?.subscribe ?? noSubscription, content?.getSnapshot ?? noSnapshot)
  const view = useSyncExternalStore(immersion.subscribe, immersion.getSnapshot)
  useLayoutEffect(() => {
    immersion.mount()
    const element = root.current
    element?.addEventListener('pointerdown', immersion.dismiss, true)
    return () => { element?.removeEventListener('pointerdown', immersion.dismiss, true); immersion.dispose() }
  }, [immersion])
  useLayoutEffect(() => {
    const element = root.current
    if (!content || !element) return
    function wheel(event: WheelEvent) {
      const state = content?.getSnapshot()
      const kind = state?.tabs.find(tab => readerTabKey(tab) === state.active)?.kind
      if (kind === 'pdf' || kind === 'ebook') immersion.wheel(event)
    }
    element.addEventListener('wheel', wheel, { capture: true, passive: false })
    return () => element.removeEventListener('wheel', wheel, true)
  }, [content, immersion])
  useEffect(() => {
    const controller = new AbortController()
    const workspace = createReaderWorkspace(latestServices.current.account)
    let mounted: ReaderContent | undefined
    void import('./mountReaderContent').then(async ({ mountReaderContent }) => {
      if (controller.signal.aborted || !host.current) return
      mounted = await mountReaderContent(host.current, latestServices.current, workspace, immersion, controller.signal)
      if (controller.signal.aborted) { mounted.dispose(); return }
      if (latestServices.current.library) mounted.workspace.enterLibrary()
      setContent(mounted)
    }).catch(cause => {
      workspace.dispose()
      if (!controller.signal.aborted && !recoverReaderModuleLoad(cause)) setError(true)
    })
    return () => { controller.abort(); mounted?.dispose(); workspace.dispose() }
  }, [immersion])

  return <div ref={root} className={`reader-immersion-root library-reader-theme-dialog react-reader-workspace is-reader-theme-${snapshot?.theme ?? 'standard'}${view.active ? ' is-immersive' : ''}${view.controlsExpanded ? ' controls-expanded' : ''}`}>
    {!content && (error
      ? <div role="alert">阅读器资源加载失败。 <button type="button" onClick={() => window.location.reload()}>重试</button></div>
      : <div className="workspace-empty" role="status">正在加载阅读器…</div>)}
    <div className="book-reader-page reader-workspace">
      {content && snapshot && <WorkspaceChrome content={content} snapshot={snapshot} services={services} immersion={immersion} view={view} />}
      <div ref={host} className="reader-content-host" />
    </div>
  </div>
}
