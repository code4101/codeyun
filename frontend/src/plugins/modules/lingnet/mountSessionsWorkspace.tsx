import React, { lazy, Suspense, useState, type ReactNode } from 'react'
import { WorkbenchDock, type WorkbenchDockHandle } from '@/components/docking/WorkbenchDock'
import { createWorkspaceState } from '@/utils/workspaceState'
import type { LingnetApi } from '@lingnet/apiClient'
import type { ChatViewEmit, ChatViewProps } from '@lingnet/chat/chatSessionController'
import { createSessionsController, type SessionsEnvironment } from '@lingnet/sessionsController'
import type { LingnetUiFeedback } from '@lingnet/uiFeedbackTypes'
import { renderSessionCategories, renderSessionsSidebar } from './LingnetSessionsSidebar'
import { lingnetPortalBatch } from './lingnetPortalBatch'
import { createRetainedChatPanes } from './retainedChatPanes'
import { SessionDocumentScope } from './sessionDocumentScope'
import type { LingnetHostApi } from './lingnetHostApi'
import type { LingnetPanelsState } from './mountLingnetPanels'
import type { SessionExcerptsView } from './LingnetSessionExcerpts'
import type { SessionDocumentContext } from './LingnetSessionDocument'
import './lingnetSessionsWorkspace.css'

const Memos = lazy(() => import('./LingnetSessionMemos'))
const Excerpts = lazy(() => import('./LingnetSessionExcerpts'))
const Context = lazy(() => import('./LingnetSessionInfo').then(module => ({ default: module.LingnetSessionContext })))
const Agents = lazy(() => import('./LingnetSessionInfo').then(module => ({ default: module.LingnetSessionAgents })))
const SideQuestions = lazy(() => import('./LingnetSideQuestions'))
const DeviceMessages = lazy(() => import('./LingnetDeviceMessages'))
const FolderDirectory = lazy(() => import('./LingnetFolderDirectory'))
const FolderPermissions = lazy(() => import('./LingnetFolderPermissions'))
const SessionPlacement = lazy(() => import('./LingnetSessionPlacement'))
const SessionDocuments = lazy(() => import('./LingnetSessionDocuments'))
const SidebarSettings = lazy(() => import('./LingnetSidebarSettings'))
const SidebarMenu = lazy(() => import('./LingnetSidebarMenu'))
const Terminal = lazy(() => import('./mountTerminalWorkspace'))

const toolEmpty = (text: string) => <p className="tool-empty">{text}</p>

function NotePanel({ children }: { children: ReactNode }) {
  return <div className="lingnet-session-note-host">
    <Suspense fallback={<p role="status">正在加载会话面板…</p>}>{children}</Suspense>
  </div>
}

function DocumentOutline({ api, signal, ai, sessionId, cwd, enabled, active, bind }: {
  api: LingnetHostApi; signal: AbortSignal; ai: string; sessionId: string; cwd: string
  enabled: boolean; active: boolean; bind(element: HTMLDivElement | null): void
}) {
  const [surface, setSurface] = useState<HTMLDivElement | null>(null)
  return <div ref={setSurface} className="document-surface lingnet-document-surface" aria-label="文档目录"
    tabIndex={enabled && active ? 0 : undefined}>
    <div ref={bind} className="document-outline-target" />
    <NotePanel>{enabled && <SessionDocuments ai={ai} sessionId={sessionId} cwd={cwd}
      surface={surface ?? undefined} active={active} api={api} signal={signal} />}</NotePanel>
  </div>
}

interface WorkspacePorts {
  api: LingnetHostApi
  chatApi: LingnetApi
  uiFeedback: LingnetUiFeedback
  signal: AbortSignal
  navigateHash(hash: string, replace: boolean): void
}

/** The TypeScript controller owns session state and the React dock owns every tool and its DOM. */
export function mountSessionsWorkspace(host: HTMLElement, initial: LingnetPanelsState, {
  api, chatApi, uiFeedback, signal, navigateHash,
}: WorkspacePorts) {
  const scope = createWorkspaceState()
  const props = scope.record({ active: initial.active, routeHash: initial.hash })
  const batch = lingnetPortalBatch(signal)
  const onMount: Array<() => void> = []
  const onDispose: Array<() => void> = []
  const watchSource = ((...args: Parameters<SessionsEnvironment['watch']>) => {
    const [source, changed, options] = args
    let immediate = options?.immediate
    return scope.watch(source, (value, previous, cleanup) => {
      const old = immediate ? undefined : previous
      immediate = false
      changed(value, old, cleanup)
    }, { ...options, phase: options?.flush === 'post' ? 'afterRender' : options?.flush })
  }) as SessionsEnvironment['watch']
  const state = createSessionsController(props, (_event, hash, replace) => navigateHash(hash, replace), {
    api: chatApi, uiFeedback, accountScoped: true, ref: scope.deepCell, shallowRef: scope.cell,
    computed: scope.computed, watch: watchSource, onMounted: callback => { onMount.push(callback) },
    onBeforeUnmount: callback => { onDispose.push(callback) },
    nextTick: async () => { await scope.afterUpdate(); await batch.afterCommit() },
  })
  const controls = { current: null as WorkbenchDockHandle | null }
  const visible = scope.cell<readonly string[]>([])
  state.dockView.value = {
    closeMobileTool: () => controls.current?.closeMobileTool(),
    isToolVisible: id => visible.value.includes(id),
  }
  const onVisibleTools = (ids: readonly string[]) => {
    if (ids.length !== visible.value.length || ids.some((id, index) => id !== visible.value[index])) visible.value = ids
  }
  const onMobileToolSelected = (id: string) => {
    if (state.documentTools.includes(id) || id === 'web') state.mobileSelection.value = id
  }
  const bindRoot = (element: HTMLDivElement | null) => { state.root.value = element ?? undefined }
  const bindOutline = (element: HTMLDivElement | null) => { state.outlineTarget.value = element }
  const bindDocument = (element: HTMLDivElement | null) => { state.documentTarget.value = element }
  const bindConversation = (element: HTMLDivElement | null) => { state.conversationElement.value = element ?? undefined }
  const bindBtwHeader = (element: HTMLDivElement | null) => { state.btwHeaderTarget.value = element ?? undefined }
  const bindBtwTitle = (element: HTMLSpanElement | null) => { state.btwTitleTarget.value = element ?? undefined }
  const panes = createRetainedChatPanes({ api: chatApi, uiFeedback, signal, getUserId: api.getUserId })

  const webSelection = scope.computed(() => {
    const selected = state.selected.value
    const info = state.currentInfo.value
    if (selected.ai === state.DEVICE || state.mirror.value || !info) return
    const current = state.current.value
    const draft = state.currentDraft.value
    const folder = state.currentFolder.value
    const props: ChatViewProps = {
      info, draftId: selected.draftId, draftFolder: draft?.folder, readonly: state.currentReadOnly.value,
      sessionId: selected.id || null, runId: current?.run_id ?? null,
      cwd: selected.id ? current?.cwd ?? '' : draft?.cwd || '',
      child: draft?.parent ? { folder: draft.folder, parent: draft.parent } : undefined,
      defaults: selected.draftId ? { ...state.folderConfig(folder, info.id) } : undefined,
    }
    const emit: ChatViewEmit = (...event) => {
      switch (event[0]) {
        case 'session': void state.onSession(event[1], event[2], event[3]); break
        case 'changed': void state.refresh(); break
        case 'context': state.acceptContext(event[1]); break
        case 'agents': state.acceptAgents(event[1]); break
        case 'defaults': state.saveFolderConfig(folder, info.id, event[1]); break
      }
    }
    return { key: state.sessionPaneKey({ ...selected, ai: info.id }), props, emit }
  })
  const excerpts = scope.computed(() => ({
    available: !!state.excerpts.key.value, saved: state.excerpts.saved.value,
    ensure: state.excerpts.ensure, toggle: state.excerpts.toggle,
  }))
  scope.watch([state.conversationElement, webSelection, excerpts], ([target, selected, excerptView]) => {
    state.conversationView.value = panes.show(target, selected, excerptView)
  }, { phase: 'afterRender', immediate: true })

  function renderExcerpts(active: boolean) {
    const store = state.excerpts
    const scope = store.key.value
    const inScope = () => {
      signal.throwIfAborted()
      if (store.key.value !== scope) throw new Error('会话已切换')
    }
    const view: SessionExcerptsView = {
      scope, rows: [...store.rows.value], loading: store.loading.value, error: store.error.value,
      ensure: store.ensure, reload: store.reload,
      read: async mid => { inScope(); return store.read(mid) },
      edit: async (mid, text) => { inScope(); return store.edit(mid, text) },
      toggle: async (mid, remove) => { if (!signal.aborted && store.key.value === scope) await store.toggle(mid, remove) },
    }
    return <NotePanel><Excerpts key={scope} view={view} signal={signal} active={active} jump={mid => {
      if (!signal.aborted && store.key.value === scope) void state.jumpToExcerpt(mid)
    }} /></NotePanel>
  }

  function renderWorkspace() {
    const { ai, id: sessionId } = state.selected.value
    const current = state.current.value
    const mirror = state.mirror.value
    const cwd = current?.cwd || ''
    const viewer = state.verifiedViewer.value
    const active = props.active && !signal.aborted
    const toolActive = (name: string) => active && visible.value.includes(name)
    const identity = { ai, sessionId }
    const sessionKey = JSON.stringify([state.viewer.value?.id, ai, sessionId])
    const tool = state.documentTool.value
    const documents = ai === 'claude-code' || ai === 'codex'
    const documentContext = (id: string): Omit<SessionDocumentContext, 'leave'> => ({
      agent: ai === 'codex' ? 'codex' : 'claude', cwd, active: tool === id,
      detailTarget: state.documentTarget.value, outlineTarget: state.outlineTarget.value,
    })
    const btw = state.btw.value
    const tools = new Map<string, ReactNode>([
      ['web', renderSessionsSidebar(state, 'web', active)],
      ['md-outline', <DocumentOutline key={sessionKey} {...identity} cwd={cwd} api={api} signal={signal} bind={bindOutline}
        enabled={!!sessionId && state.backends.value.some(item => item.id === ai) && !!viewer && !!state.viewer.value?.superuser}
        active={toolActive('md-outline')} />],
      ['session-context', <NotePanel><Context {...identity} context={state.sessionContext.value} cwd={cwd} /></NotePanel>],
      ['session-excerpts', renderExcerpts(toolActive('session-excerpts'))],
      ['session-memos', <NotePanel key={sessionKey}><Memos ai={ai} sessionId={ai === state.DEVICE ? '' : sessionId}
        active={toolActive('session-memos')} api={api} signal={signal} count={state.setMemoCount} /></NotePanel>],
      ['session-agents', <NotePanel key={JSON.stringify([ai, sessionId])}><Agents rows={state.agentRows.value} sessionId={sessionId}
        unavailable={!!mirror || ai === state.DEVICE} /></NotePanel>],
      ['btw', btw ? <NotePanel><SideQuestions key={state.viewer.value?.id ?? ''} ai={btw.ai} sessionId={btw.id} cwd={btw.cwd}
        viewerId={state.viewer.value?.id} headerTarget={state.btwHeaderTarget.value} titleTarget={state.btwTitleTarget.value}
        api={api} signal={signal} /></NotePanel> : toolEmpty('选择支持旁问的会话，即可在这里单独提问，不打断当前任务。')],
      ['session-instructions', cwd && documents ? <SessionDocumentScope kind="memory" api={api} signal={signal}
        context={{ ...documentContext('session-instructions'), mode: 'instructions' }} />
        : toolEmpty('选择有工作目录的 Claude Code 或 Codex 会话，查看相关指令文件。')],
      ['session-memory', documents ? <SessionDocumentScope kind="memory" api={api} signal={signal}
        context={{ ...documentContext('session-memory'), mode: 'memory' }} />
        : toolEmpty('选择 Claude Code 或 Codex 会话，查看和编辑原生记忆与常驻指令。')],
      ['project-skills', cwd && documents ? <SessionDocumentScope kind="skills" api={api} signal={signal}
        context={documentContext('project-skills')} />
        : toolEmpty('选择有工作目录的 Claude Code 或 Codex 会话，查看此工程可用的技能。')],
    ])
    const categories = renderSessionCategories(state)
    const menu = state.sidebarMenu.value
    const menuContent = state.sidebarMenuContent.value
    const place = state.placementSource.value
    const directory = state.directoryFolder.value
    const permissions = state.permissionFolder.value
    const { layout, request } = state.dockSnapshot.value
    const title = state.currentTitle.value
    const mainClass = 'main lingnet-sessions-content' + (!tool && ai !== state.DEVICE ? ' conversation' : '')
    return <section className="lingnet-panel" hidden={!props.active}>
      <div className="sessions-panel" ref={bindRoot}>
        {menu && menuContent && <div className="lingnet-sidebar-menu-host" key={menu.sequence}>
          <Suspense fallback={null}><SidebarMenu target={menu.target} content={menuContent} close={state.closeSideMenus}
            choose={state.chooseSidebarMenu} toggle={state.toggleSidebarFolder} /></Suspense>
        </div>}
        <WorkbenchDock layout={layout} request={request} tools={state.dock.tools} actions={state.dock}
          controls={controls} onVisibleTools={onVisibleTools} onMobileToolSelected={onMobileToolSelected}
          contentScroll="hidden" nestedMoveMenu renderTool={id => tools.get(id)}
          renderTitle={id => id === 'btw' ? <><span className="btw-heading-label">旁问</span><span ref={bindBtwTitle} /></> : undefined}
          renderActions={id => id === 'web' ? categories : id === 'btw' ? <div ref={bindBtwHeader} className="btw-header-actions" /> : undefined}>
          {state.settingsOpen.value && <NotePanel><SidebarSettings api={api} signal={signal}
            prefs={{ axis: state.axisHours.value, span: state.spanKind.value, spin: state.spinTokens.value, send: state.sendBehavior.value }}
            options={state.SIDEBAR_OPTIONS} close={() => { state.settingsOpen.value = false }} change={state.changeSidebarPreferences} /></NotePanel>}
          <section className={mainClass}>
            {!tool && title && <h2 className="current-session-title" title={title}>{title}</h2>}
            <div className="document-target" ref={bindDocument} style={tool ? undefined : { display: 'none' }} />
            <div className="conversation-content" ref={bindConversation} style={tool ? { display: 'none' } : undefined}>
              {state.sessionsOffline.value && <span className="connection-state" role="status"
                title={state.sessionsConnectionDetail.value}>{state.sessionsConnectionError.value}</span>}
              {ai === state.DEVICE && sessionId ? <NotePanel><DeviceMessages key={sessionId} peer={sessionId} api={api} signal={signal} /></NotePanel>
                : mirror && current ? <Suspense fallback={null}><Terminal session={{ ...current, replaces: current.replaces?.slice() }}
                  api={chatApi} uiFeedback={uiFeedback} signal={signal} excerpts={excerpts.value} /></Suspense> : null}
            </div>
          </section>
        </WorkbenchDock>
        {place && <NotePanel key={state.keyOf(place)}><SessionPlacement parent={state.placementParent.value} rootId={state.TOP_LEVEL}
          options={state.placementOptions.value.map(row => ({ id: state.keyOf(row.session), label: state.title(row.session), depth: row.depth }))}
          close={() => { state.placementSource.value = null }} move={state.confirmPlacement} /></NotePanel>}
        {directory && state.canConfigureFolder(directory.id) && <NotePanel key={JSON.stringify([viewer, directory.id])}>
          <FolderDirectory label={directory.name} path={directory.default_cwd || ''} viewerId={viewer} api={api} signal={signal}
            close={() => { state.directoryFolder.value = null }} save={state.saveFolderDirectory} />
        </NotePanel>}
        {permissions && state.canConfigureFolder(permissions.id) && <NotePanel key={JSON.stringify([viewer, permissions.id])}>
          <FolderPermissions folderId={permissions.id} label={permissions.name} users={state.assignableUsers.value} api={api} signal={signal}
            close={() => { state.permissionFolder.value = null }} save={state.savePermissions} />
        </NotePanel>}
      </div>
    </section>
  }

  scope.watchEffect(() => batch.set(host, renderWorkspace()))
  onMount.forEach(callback => callback())
  return {
    update(next: LingnetPanelsState) {
      props.active = next.active
      props.routeHash = next.hash
    },
    unmount() {
      panes.dispose()
      onDispose.forEach(callback => callback())
      scope.dispose()
      batch.remove(host)
    },
  }
}
