import React, { Component, lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import type { LegacyReaderContent } from './mountReaderContent'
import type { ReaderWorkspaceController } from './createReaderWorkspace'
import type { ReaderImmersion } from './readerImmersion'
import { readerChapterTarget, readerTarget } from './bookReaderRoute'
import { ReaderDockLayout, type ReaderDockTargets } from './ReaderDockLayout'
import { ReaderStatus } from './ReaderStatus'
import { isReaderModuleLoadError, recoverReaderModuleLoad } from './readerModuleRecovery'
import { readerTabKey, type ReaderTab } from './readerWorkspaceState'
import type { ReaderContextMenuActions } from './readerMenuRequest'
import { dockSides, type DockLayout } from '@/components/docking/dockLayout'
import { bookDockTools, skillDockTools } from './readerDockTools'

const PdfReader = lazy(() => import('../resource-view/PdfReader').then(({ PdfReader }) => ({ default: PdfReader })))
const SkillBookReader = lazy(() => import('./SkillBookReader').then(({ SkillBookReader }) => ({ default: SkillBookReader })))
const EbookReader = lazy(() => import('./EbookReader').then(({ EbookReader }) => ({ default: EbookReader })))
const skillToolIds = new Set(skillDockTools.map(tool => tool.id))
const bookToolIds = new Set(bookDockTools.map(tool => tool.id))
const noActions = () => ({})
const noTool = () => null

export interface NativeReaderSurface {
  workspace: ReaderWorkspaceController
  dock: ReturnType<ReaderWorkspaceController['dock']['getSnapshot']>
  immersion: ReaderImmersion
  view: ReturnType<ReaderImmersion['getSnapshot']>
  services: ReactRouteServices
  contentOnly: boolean
  shelfActive: boolean
  settingsActive: boolean
  themeClass: string
  register: (targets: ReaderDockTargets, fontSize?: number, onFontSize?: (value: number) => void) => () => void
  contextMenu: (event: MouseEvent, read: () => ReaderContextMenuActions) => void
  notify: (kind: 'info' | 'error', message: string) => void
}

function readerLoadFailure(error: unknown) {
  const reload = isReaderModuleLoadError(error)
  const message = reload ? '阅读器资源加载失败，请重试刷新页面。' : error instanceof Error ? error.message : '阅读器加载失败'
  return { message, reload }
}

class ReaderErrorBoundary extends Component<{ children: ReactNode; fallback: (message: string, retry: () => void) => ReactNode },
  { error: { cause: unknown } | null }> {
  state = { error: null as { cause: unknown } | null }
  static getDerivedStateFromError(cause: unknown) { return { error: { cause } } }
  componentDidCatch(cause: unknown) { recoverReaderModuleLoad(cause) }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    const { message, reload } = readerLoadFailure(error.cause)
    return this.props.fallback(message, () => {
      if (reload) window.location.reload()
      else this.setState({ error: null })
    })
  }
}

export function ReaderDockPlaceholder({ surface, children }: { surface: NativeReaderSurface; children: ReactNode }) {
  return <ReaderDockLayout layout={surface.dock.layout} tools={surface.workspace.dock.tools} actions={surface.workspace.dock}
    request={surface.dock.request} contentOnly={surface.contentOnly} contentScroll="auto"
    central={{ active: true, shelfActive: surface.shelfActive, settingsActive: surface.settingsActive, register: surface.register }}
    onContextMenu={event => surface.contextMenu(event, noActions)}
    renderTool={noTool} renderTitle={noTool} renderActions={noTool}>
    {children}
  </ReaderDockLayout>
}

export function NativeDocumentSurface({ tab, active, owner, surface }: { tab: ReaderTab; active: boolean; owner: string | number; surface: NativeReaderSurface }) {
  const { workspace, dock, immersion, view, services } = surface
  const { route, account, navigation } = services
  const key = readerTabKey(tab)
  const documentId = Number(tab.id)
  const currentAddress = readerTarget(route.query) === (tab.publicId ?? documentId)
  const sameOwner = () => workspace.getSnapshot().owner === owner && (account.getSnapshot().user?.id ?? 'guest') === owner
  const stillActive = () => sameOwner() && workspace.getSnapshot().state.active === key
  const sameSkillScope = () => {
    const current = workspace.getSnapshot().state.tabs.find(item => readerTabKey(item) === key)
    return sameOwner() && (!current || current.bookshelfId === tab.bookshelfId)
  }
  const title = (title: string) => {
    if (sameOwner() && title && title !== tab.title) void workspace.command({ action: 'title', key, title })
  }
  const layout = useMemo(() => {
    if (tab.kind === 'pdf') return dock.layout
    const supported = tab.kind === 'skill' ? skillToolIds : bookToolIds
    const regions = Object.fromEntries(dockSides.map(side => {
      const region = dock.layout.regions[side]
      return [side, { ...region, tools: region.tools.filter(id => supported.has(id)),
        active: region.active.filter(id => supported.has(id)) }]
    })) as DockLayout['regions']
    return { ...dock.layout, regions }
  }, [tab.kind, dock.layout])
  const tools = tab.kind === 'ebook' ? bookDockTools : tab.kind === 'skill' ? skillDockTools : workspace.dock.tools
  const readerDock = { layout, tools, actions: workspace.dock,
    request: dock.request, contentOnly: surface.contentOnly, central: {
      active, shelfActive: surface.shelfActive, settingsActive: active && surface.settingsActive, register: surface.register,
    } }
  const ownerId = typeof owner === 'number' ? owner : undefined

  return <div className="reader-tab-host" hidden={!active}>
    <ReaderErrorBoundary fallback={(message, retry) => active ? <ReaderDockPlaceholder surface={surface}>
      <div className="reader-tab-error" role="alert">{message} <button type="button" onClick={retry}>重试</button></div>
    </ReaderDockPlaceholder> : null}>
      <Suspense fallback={active ? <ReaderDockPlaceholder surface={surface}><ReaderStatus message="正在加载阅读器…" /></ReaderDockPlaceholder> : null}>
        {tab.kind === 'ebook' ? <EbookReader bookId={tab.id} owner={ownerId} active={active}
          chapterAnchor={readerChapterTarget(route.query, tab.publicId)} pageSize={tab.pageSize ?? 1600}
          paginated={tab.readingMode === 'paginated'} immersive={view.active} columns={view.active ? view.columns : 1}
          canPersist={sameOwner} title={title} notify={surface.notify} dock={readerDock} themeClass={surface.themeClass}
          contextMenu={surface.contextMenu} setTurn={turn => { if (stillActive()) immersion.setTurn(turn) }}
          setStatus={status => { if (stillActive()) immersion.setStatus(status) }} />
          : tab.kind === 'skill' ? <SkillBookReader key={tab.bookshelfId ?? ''} bookshelfId={tab.bookshelfId ?? ''} owner={ownerId} active={active}
          canPersist={sameSkillScope} title={title} notify={surface.notify}
          dock={readerDock} themeClass={surface.themeClass} contextMenu={surface.contextMenu} />
          : <PdfReader environment={{
          documentId, owner: ownerId, active, immersive: view.active, columns: view.columns,
          address: { documentId: currentAddress ? documentId : 0, structured: route.query.reading === 'structured',
            entry: typeof route.query.entry === 'string' ? route.query.entry : undefined },
          replaceAddress: changes => {
            if (!currentAddress || !stillActive()) return
            const query = { ...route.query }
            for (const [name, value] of Object.entries(changes)) {
              if (value === undefined) delete query[name]
              else query[name] = value
            }
            const href = compatibilityHref({ path: route.path, query, hash: route.hash })
            if (href !== route.fullPath) (navigation.replaceCurrent ?? ((_from, path) => navigation.replace(path)))(route.fullPath, href)
          },
          title,
          canPersist: sameOwner,
          leftOpen: () => {
            const left = workspace.dock.getSnapshot().layout.regions.left
            return left.visible && left.active.length > 0
          },
          openTool: workspace.dock.open, closeCompactTool: id => workspace.dock.requestTool({ id, action: 'close' }),
          setTurn: callback => { if (stillActive()) immersion.setTurn(callback) },
          setStatus: status => { if (stillActive()) immersion.setStatus(status) },
          notify: surface.notify,
        }} themeClass={surface.themeClass} contextMenu={surface.contextMenu} dock={readerDock} />}
      </Suspense>
    </ReaderErrorBoundary>
  </div>
}

export function LegacyReaderSurface({ surface, target }: {
  surface: NativeReaderSurface
  target: HTMLElement | null
}) {
  const host = useRef<HTMLDivElement>(null)
  const latest = useRef({ services: surface.services, target })
  latest.current = { services: surface.services, target }
  const bridge = useRef<LegacyReaderContent | null>(null)
  const { workspace } = surface
  const [failure, setFailure] = useState<ReturnType<typeof readerLoadFailure> | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    let mounted: LegacyReaderContent | undefined
    void import('./mountReaderContent').then(async ({ mountReaderContent }) => {
      if (!host.current || controller.signal.aborted) return
      mounted = await mountReaderContent(host.current, latest.current.services, workspace, controller.signal)
      if (controller.signal.aborted) { mounted.dispose(); return }
      bridge.current = mounted
      void mounted.syncRoute(latest.current.services.route.fullPath)
      mounted.setTarget(latest.current.target)
    }).catch(error => {
      if (!controller.signal.aborted && !recoverReaderModuleLoad(error)) setFailure(readerLoadFailure(error))
    })
    return () => {
      controller.abort()
      if (bridge.current === mounted) bridge.current = null
      mounted?.dispose()
    }
  }, [workspace, attempt])

  useLayoutEffect(() => { void bridge.current?.syncRoute(surface.services.route.fullPath) }, [bridge, surface.services.route.fullPath])
  useLayoutEffect(() => { bridge.current?.setTarget(target) }, [target])
  return <>
    <div ref={host} className="legacy-reader-surface" hidden />
    {failure && surface.shelfActive && <div className="reader-tab-error" role="alert">{failure.message} <button type="button" onClick={() => {
      if (failure.reload) window.location.reload()
      else { setFailure(null); setAttempt(value => value + 1) }
    }}>重试</button></div>}
  </>
}

