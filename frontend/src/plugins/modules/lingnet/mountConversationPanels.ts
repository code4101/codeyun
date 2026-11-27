import { createElement, lazy, Suspense, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, ref, Teleport, watchPostEffect, type PropType } from 'vue'
import type { LingnetApi, OutboxAttachment } from '@lingnet/api'
import type { QueuedMessageItem } from '@lingnet/chat/queuedMessageProps'
import { executionStepProps } from '@lingnet/chat/executionStepView'
import type { RunStep } from '@lingnet/chat/transcript'

const QueuedMessage = lazy(() => import('./LingnetQueuedMessage'))
const TranscriptNavigation = lazy(() => import('./LingnetTranscriptNavigation'))
const DraftImagePreview = lazy(() => import('./LingnetDraftImagePreview'))
const ExecutionStep = lazy(() => import('./LingnetExecutionStep'))
const MessageMarkdown = lazy(() => import('@/components/rich-text/LingnetMarkdownContent'))

function snapshotStep(step: RunStep): RunStep {
  if (step.kind === 'thinking') return { ...step }
  return { ...step, input: { ...step.input }, result: step.result && { ...step.result } }
}

export function mountReactPanel(signal: AbortSignal, render: () => ReactNode, hostClass = 'lingnet-session-note-host',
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

export function conversationPanels(api: Pick<LingnetApi, 'chatLocalBlob' | 'uploadFiles'>, signal: AbortSignal) {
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
  }
}
