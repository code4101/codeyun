import { createElement, lazy, Suspense, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, ref, Teleport, watchPostEffect, type PropType } from 'vue'
import type { LingnetApi, OutboxAttachment, PermissionAnswer, PermissionRequest, SessionChannel } from '@lingnet/api'
import type { QueuedMessageItem } from '@lingnet/chat/queuedMessageProps'
import type { ComposerFieldBindings } from '@lingnet/chat/composerFieldBindings'
import { executionStepProps } from '@lingnet/chat/executionStepView'
import type { RunStep } from '@lingnet/chat/transcript'
import type { TurnStyle } from '@lingnet/chat/turnStyle'
import type { LingnetModelApi } from './LingnetModelConfiguration'

const QueuedMessage = lazy(() => import('./LingnetQueuedMessage'))
const TranscriptNavigation = lazy(() => import('./LingnetTranscriptNavigation'))
const DraftImagePreview = lazy(() => import('./LingnetDraftImagePreview'))
const ExecutionStep = lazy(() => import('./LingnetExecutionStep'))
const MessageMarkdown = lazy(() => import('@/components/rich-text/LingnetMarkdownContent'))
const TurnStyleControl = lazy(() => import('./LingnetTurnStyle'))
const PermissionCard = lazy(() => import('./LingnetPermissionCard'))
const ConversationDirectory = lazy(() => import('./LingnetConversationDirectory'))
const ContextMeter = lazy(() => import('./LingnetContextMeter'))
const PermissionMode = lazy(() => import('./LingnetPermissionMode'))
const ModelConfiguration = lazy(() => import('./LingnetModelConfiguration'))
const AttachmentAction = lazy(() => import('./LingnetComposerActions').then(module => ({ default: module.LingnetAttachmentAction })))
const QueueAction = lazy(() => import('./LingnetComposerActions').then(module => ({ default: module.LingnetQueueAction })))
const SendAction = lazy(() => import('./LingnetComposerActions').then(module => ({ default: module.LingnetSendAction })))
const ComposerField = lazy(() => import('./LingnetComposerField'))

function snapshotStep(step: RunStep): RunStep {
  if (step.kind === 'thinking') return { ...step }
  return { ...step, input: { ...step.input }, result: step.result && { ...step.result } }
}

export function mountReactPanel(signal: AbortSignal, render: () => ReactNode, hostClass = 'lingnet-session-note-host',
  fallback: ReactNode = createElement('p', { role: 'status' }, '正在加载会话面板…'), tag = 'div') {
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
  return () => h(tag, { ref: host, class: hostClass })
}

export function conversationPanels(
  api: Pick<LingnetApi, 'chatLocalBlob' | 'uploadFiles' | 'directories' | 'projectDirectories'> & LingnetModelApi,
  signal: AbortSignal,
  getUserId: () => number | undefined,
) {
  return {
    composerField: defineComponent({
      props: {
        bindings: { type: Object as PropType<ComposerFieldBindings>, required: true },
        readonly: Boolean, disabled: Boolean, placeholder: String,
      },
      setup(props) {
        return mountReactPanel(signal, () => createElement(ComposerField, { ...props }), 'lingnet-composer-field-host', null)
      },
    }),
    attachmentAction: defineComponent({
      props: { narrow: Boolean, readonly: Boolean, active: Boolean },
      emits: { files: (_files: File[]) => true },
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(AttachmentAction, {
          ...props,
          onFiles: files => { if (props.active && !props.readonly && !signal.aborted) emit('files', files) },
        }), 'lingnet-composer-action-host', null, 'span')
      },
    }),
    queueAction: defineComponent({
      props: { readonly: Boolean, active: Boolean },
      emits: { action: (_kind: string) => true },
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(QueueAction, {
          ...props,
          onAction: kind => { if (props.active && !props.readonly && !signal.aborted) emit('action', kind) },
        }), 'lingnet-composer-action-host', null, 'span')
      },
    }),
    sendAction: defineComponent({
      props: { available: Boolean, tooltip: String, active: Boolean },
      emits: ['submit'],
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(SendAction, {
          available: props.available, title: props.tooltip,
          onSubmit: () => { if (props.active && !signal.aborted) emit('submit') },
        }), 'lingnet-composer-action-host', null, 'span')
      },
    }),
    modelConfiguration: defineComponent({
      props: {
        ai: { type: String, required: true }, session: { type: String, required: true },
        resource: { type: String, required: true }, model: { type: String, required: true }, effort: { type: String, required: true },
        channels: { type: Array as PropType<SessionChannel[]>, default: () => [] },
        labels: { type: Object as PropType<Record<string, string>>, default: () => ({}) },
        efforts: { type: Array as PropType<string[]>, default: () => [] },
        auto: { type: String, default: '' },
        mode: { type: String as PropType<'live' | 'draft' | 'display'>, default: 'live' },
        resourceLabel: String, revision: Number, loading: Boolean, error: String, disabled: Boolean,
      },
      emits: ['pick', 'effort', 'refresh'],
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(ModelConfiguration, {
          api, signal, ...props,
          key: JSON.stringify([props.ai, props.session]),
          channels: props.channels.map(channel => ({
            ...channel, families: channel.families.map(family => ({ ...family, models: [...family.models] })),
            availability: channel.availability && { ...channel.availability },
          })),
          labels: { ...props.labels }, efforts: [...props.efforts],
          onPick: (resource, model, source) => { if (!signal.aborted && !props.disabled) emit('pick', resource, model, source) },
          onEffort: value => { if (!signal.aborted && !props.disabled) emit('effort', value) },
          onRefresh: () => { if (!signal.aborted && !props.disabled) emit('refresh') },
        }), 'lingnet-model-config-host', null, 'span')
      },
    }),
    contextMeter: defineComponent({
      props: { used: { type: Number, required: true }, window: { type: Number, required: true } },
      setup(props) {
        return mountReactPanel(signal, () => createElement(ContextMeter, {
          used: props.used, window: props.window,
        }), 'lingnet-composer-control-host', null)
      },
    }),
    permissionMode: defineComponent({
      props: {
        value: { type: String, required: true },
        options: { type: Array as PropType<[string, string][]>, required: true },
        danger: Boolean,
      },
      emits: { change: (_value: string) => true },
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(PermissionMode, {
          value: props.value, options: props.options.map(([mode, label]) => [mode, label] as const), danger: props.danger,
          onChange: value => { if (!signal.aborted && props.options.some(([mode]) => mode === value)) emit('change', value) },
        }), 'lingnet-composer-control-host lingnet-permission-mode-host', null)
      },
    }),
    conversationDirectory: defineComponent({
      props: { path: { type: String, required: true }, readonly: Boolean, note: String },
      emits: { pick: (_path: string) => true },
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(ConversationDirectory, {
          api, signal, getUserId, ...props,
          onPick: path => { if (!signal.aborted && !props.readonly) emit('pick', path) },
        }), 'lingnet-cwd-host', null)
      },
    }),
    permissionCard: defineComponent({
      props: { request: { type: Object as PropType<PermissionRequest>, required: true }, busy: Boolean, harnessLabel: String },
      emits: { answer: (_reply: PermissionAnswer) => true },
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(PermissionCard, {
          request: { ...props.request }, busy: props.busy, harnessLabel: props.harnessLabel,
          onAnswer: reply => { if (!signal.aborted && !props.busy) emit('answer', reply) },
        }), 'lingnet-permission-host', null)
      },
    }),
    turnStyle: defineComponent({
      props: { modelValue: { type: Object as PropType<TurnStyle>, required: true },
        scope: { type: String as PropType<'once' | 'conversation'>, default: 'once' } },
      emits: ['update:modelValue', 'update:scope'],
      setup(props, { emit }) {
        return mountReactPanel(signal, () => createElement(TurnStyleControl, {
          value: { ...props.modelValue }, scope: props.scope,
          change: value => { if (!signal.aborted) emit('update:modelValue', value) },
          changeScope: scope => { if (!signal.aborted) emit('update:scope', scope) },
        }), 'lingnet-turn-style-host', null)
      },
    }),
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
  }
}
