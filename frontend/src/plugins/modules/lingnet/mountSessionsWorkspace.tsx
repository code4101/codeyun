import React from 'react'
import { computed, createVNode, defineComponent, h, onBeforeUnmount, ref, Teleport, watch, watchPostEffect } from 'vue'
import type { ChatViewEmit, ChatViewProps } from '@lingnet/chat/chatSessionController'
import { useSessionsController } from '@lingnet/sessionsController'
import { renderSessionCategories, renderSessionsSidebar } from './LingnetSessionsSidebar'
import { lingnetPortalBatch } from './lingnetPortalBatch'
import { createRetainedChatPanes } from './retainedChatPanes'
import './lingnetSessionsWorkspace.css'

const toolEmpty = (text: string) => h('p', { class: 'tool-empty' }, text)

/** The sessions shell connects its selection and side panels to the React conversation panes. */
export function sessionsWorkspaceView(ports: Parameters<typeof createRetainedChatPanes>[0]) {
  const { signal } = ports
  const batch = lingnetPortalBatch(signal)
  return defineComponent({
    props: { routeHash: { type: String, required: true }, active: Boolean },
    emits: ['navigate'],
    setup(props, { emit }) {
      const state = useSessionsController(props, emit)
      const {
        sidebarMenu: SidebarMenu, sessionDock: DockWorkspace, terminalView: TerminalView,
        sessionDocuments: SessionDocumentsPanel, folderDirectory: FolderDirectoryDialog, folderPermissions: FolderPermissionsDialog,
        sessionPlacement: SessionPlacementDialog, sidebarSettings: SidebarSettingsDialog, skills: SkillsPanel, memory: MemoryPanel,
        memos: SessionMemosPanel, excerpts: SessionExcerptsPanel, context: SessionContextPanel, agents: SessionAgentsPanel,
        sideQuestions: BtwPanel, deviceMessages: MessagesPanel,
      } = state.documentPanels as Required<NonNullable<typeof state.documentPanels>>
      const categoriesHost = ref<HTMLElement>()
      const sidebarHost = ref<HTMLElement>()
      const mainHost = ref<HTMLElement>()
      const isActive = () => props.active !== false && !signal.aborted
      const bindDocument = (element: HTMLDivElement | null) => { state.documentTarget.value = element }
      const bindConversation = (element: HTMLDivElement | null) => { state.conversationElement.value = element ?? undefined }
      const panes = createRetainedChatPanes(ports)
      const webSelection = computed(() => {
        const selected = state.selected.value
        const info = state.currentInfo.value
        if (selected.ai === state.DEVICE || state.mirror.value || !info) return
        const current = state.current.value
        const draft = state.currentDraft.value
        const folder = state.currentFolder.value
        const settings = selected.draftId ? { ...state.folderConfig(folder, info.id) } : undefined
        const props: ChatViewProps = {
          info, draftId: selected.draftId, draftFolder: draft?.folder, readonly: state.currentReadOnly.value,
          sessionId: selected.id || null, runId: current?.run_id ?? null,
          cwd: selected.id ? current?.cwd ?? '' : draft?.cwd || '',
          child: draft?.parent ? { folder: draft.folder, parent: draft.parent } : undefined,
          defaults: settings,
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
      const excerpts = computed(() => ({
        available: !!state.excerpts.key.value, saved: state.excerpts.saved.value,
        ensure: state.excerpts.ensure, toggle: state.excerpts.toggle,
      }))
      watch([state.conversationElement, webSelection, excerpts], ([target, selected, excerptView]) => {
        state.conversationView.value = panes.show(target, selected, excerptView)
      }, { flush: 'post', immediate: true })

      watchPostEffect(() => {
        if (categoriesHost.value) batch.set(categoriesHost.value, renderSessionCategories(state))
        if (sidebarHost.value) batch.set(sidebarHost.value, renderSessionsSidebar(state, 'web', isActive()))
      })
      watchPostEffect(() => {
        if (!mainHost.value) return
        const documentOpen = !!state.documentTool.value
        const title = state.currentTitle.value
        const conversation = !documentOpen && state.selected.value.ai !== state.DEVICE
        batch.set(mainHost.value, <section className={`main lingnet-sessions-content${conversation ? ' conversation' : ''}`}>
          {!documentOpen && title && <h2 className="current-session-title" title={title}>{title}</h2>}
          <div className="document-target" ref={bindDocument} style={documentOpen ? undefined : { display: 'none' }} />
          <div className="conversation-content" ref={bindConversation} style={documentOpen ? { display: 'none' } : undefined} />
        </section>)
      })
      onBeforeUnmount(() => {
        panes.dispose()
        for (const target of [categoriesHost.value, sidebarHost.value, mainHost.value]) if (target) batch.remove(target)
      })

      function renderConversation() {
        const selected = state.selected.value
        const current = state.current.value
        const mirror = state.mirror.value
        return [
          state.sessionsOffline.value ? h('span', { class: 'connection-state', role: 'status',
            title: state.sessionsConnectionDetail.value }, state.sessionsConnectionError.value) : null,
          selected.ai === state.DEVICE && selected.id ? h(MessagesPanel, { peer: selected.id })
            : mirror && current ? h(TerminalView, { session: current }) : null,
        ]
      }

      const toolActive = (name: string) => isActive() && !!state.dockView.value?.isToolVisible(name)
      const sessionKey = () => JSON.stringify([state.viewer.value?.id, state.selected.value.ai, state.selected.value.id])
      const sessionIdentity = () => ({ ai: state.selected.value.ai, sessionId: state.selected.value.id })
      const cwd = () => state.current.value?.cwd || ''
      const supportsDocuments = () => ['claude-code', 'codex'].includes(state.selected.value.ai)
      const documentProps = (tool: string) => ({
        agent: state.selected.value.ai === 'codex' ? 'codex' : 'claude',
        cwd: state.current.value?.cwd, detailTarget: state.documentTarget.value, outlineTarget: state.outlineTarget.value,
        detailActive: state.documentTool.value === tool,
      })

      const slots = {
        'web-actions': () => h('span', { ref: categoriesHost, style: 'display: contents' }),
        web: () => h('div', { ref: sidebarHost, style: 'display: contents' }),
        'md-outline': () => h(SessionDocumentsPanel, {
          key: sessionKey(), ...sessionIdentity(), cwd: cwd(), active: toolActive('md-outline'),
          enabled: !!state.selected.value.id && state.backends.value.some(item => item.id === state.selected.value.ai)
            && !!state.verifiedViewer.value && !!state.viewer.value?.superuser,
        }, { default: () => h('div', { ref: state.outlineTarget, class: 'document-outline-target' }) }),
        'session-context': () => h(SessionContextPanel, { ...sessionIdentity(), context: state.sessionContext.value, cwd: cwd() }),
        'session-excerpts': () => h(SessionExcerptsPanel, { active: toolActive('session-excerpts'), onJump: state.jumpToExcerpt }),
        'session-memos': () => h(SessionMemosPanel, { key: sessionKey(), ...sessionIdentity(),
          sessionId: state.selected.value.ai === state.DEVICE ? '' : state.selected.value.id,
          active: toolActive('session-memos'), onCount: state.setMemoCount }),
        'session-agents': () => h(SessionAgentsPanel, {
          key: JSON.stringify([state.selected.value.ai, state.selected.value.id]), rows: state.agentRows.value, sessionId: state.selected.value.id,
          unavailable: !!state.mirror.value || state.selected.value.ai === state.DEVICE,
        }),
        'btw-title': () => [h('span', { class: 'btw-heading-label' }, '旁问'), h('span', { ref: state.btwTitleTarget })],
        'btw-actions': () => h('div', { ref: state.btwHeaderTarget, class: 'btw-header-actions' }),
        btw: () => state.btw.value ? h(BtwPanel, {
          ai: state.btw.value.ai, sessionId: state.btw.value.id, cwd: state.btw.value.cwd, viewerId: state.viewer.value?.id,
          headerTarget: state.btwHeaderTarget.value, titleTarget: state.btwTitleTarget.value,
        }) : toolEmpty('选择支持旁问的会话，即可在这里单独提问，不打断当前任务。'),
        'session-instructions': () => cwd() && supportsDocuments()
          ? h(MemoryPanel, { ...documentProps('session-instructions'), mode: 'instructions' })
          : toolEmpty('选择有工作目录的 Claude Code 或 Codex 会话，查看相关指令文件。'),
        'session-memory': () => supportsDocuments() ? h(MemoryPanel, { ...documentProps('session-memory'), mode: 'memory' })
          : toolEmpty('选择 Claude Code 或 Codex 会话，查看和编辑原生记忆与常驻指令。'),
        'project-skills': () => cwd() && supportsDocuments() ? h(SkillsPanel, documentProps('project-skills'))
          : toolEmpty('选择有工作目录的 Claude Code 或 Codex 会话，查看此工程可用的技能。'),
        default: () => [
          state.settingsOpen.value ? h(SidebarSettingsDialog, {
            prefs: { axis: state.axisHours.value, span: state.spanKind.value, spin: state.spinTokens.value, send: state.sendBehavior.value },
            options: state.SIDEBAR_OPTIONS, onClose: () => { state.settingsOpen.value = false }, onChange: state.changeSidebarPreferences,
          }) : null,
          h('div', { ref: mainHost, style: 'display: contents' }),
          state.conversationElement.value ? createVNode(Teleport, { to: state.conversationElement.value }, renderConversation()) : null,
        ],
      }

      return () => {
        const menu = state.sidebarMenu.value
        const menuContent = state.sidebarMenuContent.value
        const place = state.placementSource.value
        const directory = state.directoryFolder.value
        const permissions = state.permissionFolder.value
        const viewer = state.verifiedViewer.value
        return h('div', { ref: state.root, class: 'sessions-panel' }, [
          menu && menuContent ? h(SidebarMenu, { key: menu.sequence, target: menu.target, content: menuContent,
            onClose: state.closeSideMenus, onChoose: state.chooseSidebarMenu, onToggle: state.toggleSidebarFolder }) : null,
          h(DockWorkspace, { ref: state.dockView, dock: state.dock, contentScroll: 'hidden', onToolSelected: (id: string) => {
            if (state.documentTools.includes(id) || id === 'web') state.mobileSelection.value = id
          } }, slots),
          place ? h(SessionPlacementDialog, { key: state.keyOf(place), parent: state.placementParent.value, rootId: state.TOP_LEVEL,
            options: state.placementOptions.value.map(row => ({ id: state.keyOf(row.session), label: state.title(row.session), depth: row.depth })),
            onClose: () => { state.placementSource.value = null }, onMove: state.confirmPlacement,
          }) : null,
          directory && state.canConfigureFolder(directory.id) ? h(FolderDirectoryDialog, {
            key: JSON.stringify([viewer, directory.id]), label: directory.name, path: directory.default_cwd || '', viewerId: viewer,
            onClose: () => { state.directoryFolder.value = null }, onSave: state.saveFolderDirectory,
          }) : null,
          permissions && state.canConfigureFolder(permissions.id) ? h(FolderPermissionsDialog, {
            key: JSON.stringify([viewer, permissions.id]), folderId: permissions.id, label: permissions.name,
            users: state.assignableUsers.value, onClose: () => { state.permissionFolder.value = null }, onSave: state.savePermissions,
          }) : null,
        ])
      }
    },
  })
}
