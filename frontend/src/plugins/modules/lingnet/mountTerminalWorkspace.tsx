import React, { useCallback } from 'react'
import { createVNode, defineComponent, h, inject, onBeforeUnmount, ref, shallowRef, Teleport, watchPostEffect, type PropType } from 'vue'
import type { Session } from '@lingnet/api'
import { useExecutionStepView } from '@lingnet/chat/executionStepView'
import { useQueuedMessageView, useSessionQueueView } from '@lingnet/chat/queuedMessageView'
import { useTranscriptNavigationView } from '@lingnet/chat/transcriptNavigationView'
import { SESSION_DOCUMENT_PANELS } from '@lingnet/sessionDocumentPanels'
import { useTerminalSession } from '@lingnet/terminalSessionController'
import { lingnetPortalBatch } from './lingnetPortalBatch'
import './lingnetTerminalWorkspace.css'

interface TerminalWorkspaceProps {
  control: boolean
  loading: boolean
  scroller: (element: HTMLDivElement | null) => void
  approval: (element: HTMLDivElement | null) => void
  composer: (element: HTMLElement | null) => void
  loadOlder: () => Promise<void>
  drop: (event: DragEvent) => void
}

function TerminalWorkspace({ control, loading, scroller, approval, composer, loadOlder, drop }: TerminalWorkspaceProps) {
  const scrollElement = useTerminalScroller(scroller, loadOlder)
  return <div className="terminal lingnet-terminal-workspace">
    <div ref={scrollElement} className={loading ? 'messages loading-history' : 'messages'} />
    <div ref={approval} style={{ display: 'contents' }} />
    {control && <footer ref={composer} className="composer" onDragOver={event => event.preventDefault()} onDrop={event => {
      event.preventDefault()
      drop(event.nativeEvent)
    }} />}
  </div>
}

function useTerminalScroller(bind: TerminalWorkspaceProps['scroller'], loadOlder: TerminalWorkspaceProps['loadOlder']) {
  return useCallback((element: HTMLDivElement | null) => {
    if (!element) return
    const scroll = () => { void loadOlder() }
    element.addEventListener('scroll', scroll, { passive: true })
    bind(element)
    return () => {
      element.removeEventListener('scroll', scroll)
      bind(null)
    }
  }, [bind, loadOlder])
}

/** Keep the transcript nodes in the session's injection scope until its Vue controller is replaced. */
export function terminalWorkspaceView(signal: AbortSignal) {
  const batch = lingnetPortalBatch(signal)
  return defineComponent({
    props: { session: { type: Object as PropType<Session>, required: true } },
    setup(props) {
      const host = ref<HTMLElement>()
      const approvalTarget = shallowRef<HTMLElement>()
      const composerTarget = shallowRef<HTMLElement>()
      const state = useTerminalSession(props)
      const panels = inject(SESSION_DOCUMENT_PANELS)!
      const HistoryLoading = panels.historyLoading!
      const MessageItem = panels.messageItem!
      const TerminalApproval = panels.terminalApproval!
      const TerminalComposer = panels.terminalComposer!
      const TranscriptProcess = panels.transcriptProcess!
      const ExecutionStep = useExecutionStepView()
      const QueuedMessage = useQueuedMessageView()
      const SessionQueue = useSessionQueueView()
      const TranscriptNavigation = useTranscriptNavigationView()

      const bindScroller: TerminalWorkspaceProps['scroller'] = element => { state.scroller.value = element ?? undefined }
      const bindApproval: TerminalWorkspaceProps['approval'] = element => { approvalTarget.value = element ?? undefined }
      const bindComposer: TerminalWorkspaceProps['composer'] = element => { composerTarget.value = element ?? undefined }
      watchPostEffect(() => {
        if (host.value) batch.set(host.value, <TerminalWorkspace control={!!state.current.value.control} loading={state.loading.value}
          scroller={bindScroller} approval={bindApproval} composer={bindComposer} loadOlder={state.loadOlder} drop={state.onDrop} />)
      })
      onBeforeUnmount(() => { if (host.value) batch.remove(host.value) })

      const transcript = () => [
        state.loading.value ? h(HistoryLoading) : null,
        h(TranscriptNavigation, { scroller: state.scroller.value }),
        state.loadingOlder.value ? h('div', { class: 'older' }, '加载更早的消息…') : null,
        ...state.blocks.value.map(block => {
          if ('steps' in block) return h(TranscriptProcess, {
            key: block.key, label: block.label, open: state.openProcesses.value.has(block.key),
            onToggle: () => state.toggleProcess(block.key),
          }, { default: () => block.steps.map(step => 'steps' in step
            ? h(ExecutionStep, { key: step.key, steps: step.steps })
            : h(MessageItem, { key: step.key, item: step.item })) })
          if ('run' in block) return h(ExecutionStep, { key: block.key, steps: block.run })
          const key = block.item.key
          const execution = state.turnExecutions.value.get(key)
          return h(MessageItem, {
            key: block.key, item: block.item, turnEnd: state.turnEnds.value.has(key), modelLabel: state.turnModels.value.get(key),
            executionLabel: execution?.title, executionSummary: execution?.label, running: state.busy.value,
          })
        }),
        state.busy.value ? h('div', { class: 'working' }, [
          h('span', { class: 'spinner' }), h('span', { class: 'progress' }, state.workingText.value),
          state.current.value.control ? h('button', { class: 'stop', title: '打断（同终端里按 Esc）', onClick: state.stop }, '停止') : null,
        ]) : null,
      ]

      const composer = () => [
        h(SessionQueue, {
          key: state.current.value.id, ai: 'claude-code', session: state.current.value.id,
          items: state.outbox.value, 'onUpdate:items': (items: typeof state.outbox.value) => { state.outbox.value = items },
          paused: state.outboxPaused.value, canGuide: !state.waiting.value, plan: state.plan.value, auto: state.autoplan.value,
          onChanged: state.pullOutbox, onPlan: state.startPlan, onDismiss: state.dismissPlan, onAuto: state.setAutoplan,
        }),
        ...state.localQueued.value.map(item => h(QueuedMessage, {
          key: item.id, item, editable: item.phase !== 'submitting', canEdit: false, canRetry: !!item.error,
          status: item.error ? '未能发送' : '本地待发送', statusTip: item.error || item.detail || '已保存到浏览器，连接恢复后提交', held: true,
          onRemove: () => state.drop(item.id), onRetry: () => state.retryLocal(item.id),
        })),
        h(TerminalComposer, { text: state.draft.value, placeholder: state.placeholder.value, images: state.composerImages.value, bindings: state.composerBindings }),
      ]

      return () => [
        h('div', { ref: host, style: 'display: contents' }),
        state.scroller.value ? createVNode(Teleport, { key: 'transcript', to: state.scroller.value }, transcript()) : null,
        approvalTarget.value && state.current.value.control && state.waiting.value
          ? createVNode(Teleport, { key: 'approval', to: approvalTarget.value }, [h(TerminalApproval, {
            sessionId: state.current.value.id, screen: state.screen.value, revision: state.screenRevision.value,
            choice: state.choice.value, onAnswer: state.answerChoice,
          })]) : null,
        composerTarget.value && state.current.value.control
          ? createVNode(Teleport, { key: 'composer', to: composerTarget.value }, composer()) : null,
      ]
    },
  })
}
