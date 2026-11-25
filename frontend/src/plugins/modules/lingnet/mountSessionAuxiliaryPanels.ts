import { createElement, lazy, Suspense, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, ref, Teleport, watchPostEffect, type PropType } from 'vue'
import { injectSessionExcerpts } from '@lingnet/chat/sessionExcerpts'
import type { SessionContext } from '@lingnet/chat/contextEvidence'
import type { AgentRow } from '@lingnet/chat/subagents'
import type { LingnetHostApi } from './lingnetHostApi'
import type { SessionExcerptsView } from './LingnetSessionExcerpts'
import type { FolderPermissions, FolderUser, OutboxAttachment } from '@lingnet/api'
import type { PlacementOption } from './LingnetSessionPlacement'
import type { SidebarPreferences, SidebarSettingOptions } from '@lingnet/sessionDocumentPanels'
import type { QueuedMessageItem } from '@lingnet/chat/queuedMessageProps'
import { executionStepProps } from '@lingnet/chat/executionStepView'
import type { RunStep } from '@lingnet/chat/transcript'

const Memos = lazy(() => import('./LingnetSessionMemos'))
const Excerpts = lazy(() => import('./LingnetSessionExcerpts'))
const Context = lazy(() => import('./LingnetSessionInfo').then(module => ({ default: module.LingnetSessionContext })))
const Agents = lazy(() => import('./LingnetSessionInfo').then(module => ({ default: module.LingnetSessionAgents })))
const SideQuestions = lazy(() => import('./LingnetSideQuestions'))
const DeviceMessages = lazy(() => import('./LingnetDeviceMessages'))
const FolderDirectory = lazy(() => import('./LingnetFolderDirectory'))
const FolderPermissionsDialog = lazy(() => import('./LingnetFolderPermissions'))
const SessionPlacement = lazy(() => import('./LingnetSessionPlacement'))
const SessionDocuments = lazy(() => import('./LingnetSessionDocuments'))
const SidebarSettings = lazy(() => import('./LingnetSidebarSettings'))
const QueuedMessage = lazy(() => import('./LingnetQueuedMessage'))
const TranscriptNavigation = lazy(() => import('./LingnetTranscriptNavigation'))
const DraftImagePreview = lazy(() => import('./LingnetDraftImagePreview'))
const ExecutionStep = lazy(() => import('./LingnetExecutionStep'))
const MessageMarkdown = lazy(() => import('./LingnetMarkdownContent'))

function snapshotStep(step: RunStep): RunStep {
  if (step.kind === 'thinking') return { ...step }
  return { ...step, input: { ...step.input }, result: step.result && { ...step.result } }
}

function mountReactPanel(signal: AbortSignal, render: () => ReactNode, hostClass = 'lingnet-session-note-host',
  fallback: ReactNode = createElement('p', { role: 'status' }, '正在加载会话面板…')) {
  const host = ref<HTMLElement>()
  let root: Root | undefined
  watchPostEffect(() => {
    if (!host.value || signal.aborted) return
    root ??= createRoot(host.value)
    root.render(createElement(Suspense, { fallback }, render()))
  })
  onBeforeUnmount(() => {
    const mounted = root
    queueMicrotask(() => mounted?.unmount())
  })
  return () => h('div', { ref: host, class: hostClass })
}

export function sessionAuxiliaryPanels(api: LingnetHostApi, signal: AbortSignal) {
  return {
    messageMarkdown: defineComponent({
      props: { markdown: { type: String, required: true }, enableAnimate: Boolean, localFiles: Boolean },
      setup(props) {
        return mountReactPanel(signal, () => createElement(MessageMarkdown, {
          text: props.markdown, localFiles: props.localFiles, live: props.enableAnimate,
        }), 'lingnet-message-markdown-host', null)
      },
    }),
    executionStep: defineComponent({
      props: executionStepProps,
      setup(props) {
        return mountReactPanel(signal, () => createElement(ExecutionStep, {
          step: props.step && snapshotStep(props.step), steps: props.steps?.map(snapshotStep), running: props.running, signal,
        }), 'lingnet-execution-step-host', null)
      },
    }),
    draftImagePreview: defineComponent({
      props: {
        src: { type: String, required: true }, alt: { type: String, required: true },
        images: Array as PropType<string[]>, active: { type: Boolean, default: true },
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(DraftImagePreview, { ...props, signal }), 'lingnet-draft-image-host', null)
      },
    }),
    transcriptNavigation: defineComponent({
      props: { scroller: Object as PropType<HTMLElement> },
      setup(props) {
        return mountReactPanel(signal, () => props.scroller && createElement(TranscriptNavigation, {
          scroller: props.scroller, signal,
        }), 'prompt-rail lingnet-transcript-nav-host', null)
      },
    }),
    queuedMessage: defineComponent({
      props: {
        item: { type: Object as PropType<QueuedMessageItem>, required: true }, status: { type: String, required: true },
        statusTip: String, textTip: String, held: Boolean, editable: Boolean,
        canEdit: { type: Boolean, default: true }, editing: Boolean, draft: String,
        files: Array as PropType<OutboxAttachment[]>, canGuide: Boolean, canRetry: Boolean,
        draggable: Boolean, lifted: Boolean, dropSide: String,
      },
      emits: ['edit', 'save', 'key', 'update:draft', 'remove', 'guide', 'retry', 'update:files', 'files-busy', 'dragstart'],
      setup(props, { emit, slots }) {
        const comments = ref<HTMLElement>()
        const send = (name: Parameters<typeof emit>[0], ...args: unknown[]) => { if (!signal.aborted) emit(name, ...args) }
        const actions = {
          comments: (node: HTMLElement | null) => { comments.value = node ?? undefined },
          edit: () => send('edit'), save: () => send('save'), keydown: (event: KeyboardEvent) => send('key', event),
          change: (value: string) => send('update:draft', value), remove: () => send('remove'),
          guide: () => send('guide'), retry: () => send('retry'), setFiles: (files: OutboxAttachment[]) => send('update:files', files),
          filesBusy: (busy: boolean) => send('files-busy', busy), startDrag: (event: DragEvent) => send('dragstart', event),
        }
        const panel = mountReactPanel(signal, () => createElement(QueuedMessage, {
          ...props, ...actions, api, signal,
          item: { ...props.item, attachments: props.item.attachments.map(file => ({ ...file })) },
          files: props.files?.map(file => ({ ...file })),
        }), 'lingnet-queue-react-host')
        return () => h('div', { class: ['queued lingnet-queued-row', props.item.state,
          { editing: props.editing, movable: props.draggable, lifted: props.lifted },
          props.dropSide && `drop-${props.dropSide}`] }, [panel(),
          comments.value && slots.comments ? h(Teleport, { to: comments.value }, slots.comments()) : null])
      },
    }),
    sidebarSettings: defineComponent({
      props: {
        prefs: { type: Object as PropType<SidebarPreferences>, required: true },
        options: { type: Object as PropType<SidebarSettingOptions>, required: true },
      },
      emits: ['close', 'change'],
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(SidebarSettings, {
          ...props, api, signal, close: () => emit('close'),
          change: (value: Partial<SidebarPreferences>) => { if (!signal.aborted) emit('change', value) },
        }))
      },
    }),
    sessionDocuments: defineComponent({
      props: {
        ai: { type: String, required: true }, sessionId: { type: String, required: true },
        cwd: { type: String, required: true }, enabled: Boolean, active: Boolean,
      },
      setup(props, { slots }) {
        const surface = ref<HTMLElement>()
        const panel = mountReactPanel(signal, () => props.enabled && createElement(SessionDocuments, {
          ai: props.ai, sessionId: props.sessionId, cwd: props.cwd, active: props.active,
          surface: surface.value, api, signal,
        }))
        return () => h('div', {
          ref: surface, class: 'document-surface lingnet-document-surface', 'aria-label': '文档目录',
          tabindex: props.enabled && props.active ? 0 : undefined,
        }, [slots.default?.(), panel()])
      },
    }),
    folderDirectory: defineComponent({
      props: {
        label: { type: String, required: true }, path: { type: String, required: true }, viewerId: String,
      },
      emits: ['close', 'save'],
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(FolderDirectory, {
          ...props, api, signal, close: () => emit('close'), save: (path: string) => { if (!signal.aborted) emit('save', path) },
        }))
      },
    }),
    folderPermissions: defineComponent({
      props: {
        folderId: { type: String, required: true }, label: { type: String, required: true },
        users: { type: Array as PropType<FolderUser[]>, required: true },
      },
      emits: ['close', 'save'],
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(FolderPermissionsDialog, {
          ...props, api, signal, close: () => emit('close'),
          save: (value: FolderPermissions) => { if (!signal.aborted) emit('save', value) },
        }))
      },
    }),
    sessionPlacement: defineComponent({
      props: {
        options: { type: Array as PropType<PlacementOption[]>, required: true },
        parent: { type: String, required: true }, rootId: { type: String, required: true },
      },
      emits: ['close', 'move'],
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(SessionPlacement, {
          ...props, close: () => emit('close'), move: (id: string) => { if (!signal.aborted) emit('move', id) },
        }))
      },
    }),
    deviceMessages: defineComponent({
      props: { peer: { type: String, required: true } },
      setup(props) {
        return mountReactPanel(signal, () => createElement(DeviceMessages, { ...props, api, signal, key: props.peer }))
      },
    }),
    sideQuestions: defineComponent({
      props: {
        ai: { type: String, required: true },
        sessionId: { type: String, required: true },
        cwd: { type: String, required: true },
        viewerId: String,
        headerTarget: Object as PropType<HTMLElement | null>,
        titleTarget: Object as PropType<HTMLElement | null>,
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(SideQuestions, {
          ...props, api, signal, key: props.viewerId ?? '',
        }))
      },
    }),
    context: defineComponent({
      props: {
        context: { type: Object as PropType<SessionContext | null>, default: null },
        cwd: { type: String, required: true },
        ai: { type: String, required: true },
        sessionId: { type: String, required: true },
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(Context, { ...props }))
      },
    }),
    agents: defineComponent({
      props: {
        rows: { type: Array as PropType<AgentRow[] | null>, default: null },
        sessionId: { type: String, required: true },
        unavailable: Boolean,
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(Agents, { ...props }))
      },
    }),
    memos: defineComponent({
      props: { ai: { type: String, required: true }, sessionId: { type: String, required: true }, active: Boolean },
      emits: ['count'],
      setup(props, { emit }) {
        const count = (ai: string, session: string, size: number) => emit('count', ai, session, size)
        return mountReactPanel(signal, () => createElement(Memos, {
          ...props, key: JSON.stringify([props.ai, props.sessionId]), api, signal, count,
        }))
      },
    }),
    excerpts: defineComponent({
      props: { active: Boolean },
      emits: ['jump'],
      setup(props, { emit }) {
        const store = injectSessionExcerpts()
        if (!store) throw new Error('会话摘录状态尚未连接')
        return mountReactPanel(signal, () => {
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
          return createElement(Excerpts, { key: scope, view, signal, active: props.active, jump: mid => {
            if (!signal.aborted && store.key.value === scope) emit('jump', mid)
          } })
        })
      },
    }),
  }
}
