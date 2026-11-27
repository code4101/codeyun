import React, { useCallback, type CSSProperties } from 'react'
import { createVNode, defineComponent, h, inject, onBeforeUnmount, ref, shallowRef, Teleport, watchPostEffect, type PropType } from 'vue'
import type { ChatViewEvents, ChatViewHandle, ChatViewProps } from '@lingnet/chat/chatSessionController'
import { useChatSession } from '@lingnet/chat/chatSessionController'
import type { DisplayItem } from '@lingnet/chat/display'
import { useExecutionStepView } from '@lingnet/chat/executionStepView'
import { useModelConfigurationView } from '@lingnet/chat/modelConfigurationView'
import { useQueuedMessageView, useSessionQueueView } from '@lingnet/chat/queuedMessageView'
import { useTranscriptNavigationView } from '@lingnet/chat/transcriptNavigationView'
import { formatChineseCompactNumber } from '@lingnet/numberFormat'
import { SESSION_DOCUMENT_PANELS } from '@lingnet/sessionDocumentPanels'
import { lingnetPortalBatch } from './lingnetPortalBatch'
import './lingnetChatWorkspace.css'

type Bind = (element: HTMLElement | null) => void
interface WorkspaceLayout {
  height?: number
  loading: boolean
  dragging: boolean
  resized: boolean
  bindRoot: Bind
  bindScroll: Bind
  bindExtras: Bind
  bindEditor: Bind
  rememberPosition: () => void
  dragOver: (event: DragEvent) => void
  dragLeave: (event: DragEvent) => void
  drop: (event: DragEvent) => void
}

function ChatWorkspace(props: WorkspaceLayout) {
  const { bindScroll, rememberPosition, dragOver, dragLeave, drop } = props
  const attachScroll = useCallback((element: HTMLDivElement | null) => {
    if (!element) return
    element.addEventListener('scroll', rememberPosition, { passive: true })
    bindScroll(element)
    return () => {
      element.removeEventListener('scroll', rememberPosition)
      bindScroll(null)
    }
  }, [bindScroll, rememberPosition])
  const attachComposer = useCallback((element: HTMLElement | null) => {
    if (!element) return
    const handleDrop = (event: DragEvent) => { event.preventDefault(); drop(event) }
    // The controller measures the footer via the native dragleave currentTarget.
    element.addEventListener('dragover', dragOver)
    element.addEventListener('dragleave', dragLeave)
    element.addEventListener('drop', handleDrop)
    return () => {
      element.removeEventListener('dragover', dragOver)
      element.removeEventListener('dragleave', dragLeave)
      element.removeEventListener('drop', handleDrop)
    }
  }, [dragOver, dragLeave, drop])
  const style = props.height === undefined ? undefined : {
    maxHeight: props.height, '--chat-visible-height': `${props.height}px`,
  } as CSSProperties
  return <div ref={props.bindRoot} className="lingnet-chat" style={style}>
    <section className="chat">
      <div ref={attachScroll} className={props.loading ? 'messages loading-history' : 'messages'} />
      <footer ref={attachComposer} className={props.dragging ? 'composer dragging' : 'composer'}>
        <div ref={props.bindExtras} className="composer-extras" />
        <div ref={props.bindEditor} className={props.resized ? 'composer-editor resized' : 'composer-editor'} />
      </footer>
    </section>
  </div>
}

const chatProps = {
  info: { type: Object as PropType<ChatViewProps['info']>, required: true },
  sessionId: { type: [String, null] as PropType<ChatViewProps['sessionId']>, required: true },
  draftId: String,
  child: Object as PropType<ChatViewProps['child']>,
  runId: String as PropType<ChatViewProps['runId']>,
  cwd: String,
  embedded: Boolean,
  defaults: Object as PropType<ChatViewProps['defaults']>,
  readonly: Boolean,
  messageActions: Array as PropType<ChatViewProps['messageActions']>,
} as const

/** Keep Vue injection and KeepAlive at the session boundary while React owns the workspace DOM. */
export function chatWorkspaceView(signal: AbortSignal) {
  const batch = lingnetPortalBatch(signal)
  const events: (keyof ChatViewEvents)[] = ['session', 'changed', 'context', 'agents', 'defaults', 'messageAction', 'messageActionDrag']
  return defineComponent({
    props: chatProps,
    emits: events,
    setup(props, { emit, expose }) {
      const state = useChatSession(props, emit)
      expose({ appendText: state.appendText, addQuote: state.addQuote, jumpToMessage: state.jumpToMessage } satisfies ChatViewHandle)

      const panels = inject(SESSION_DOCUMENT_PANELS)!
      const {
        historyLoading: HistoryLoading, historyEarlier: HistoryEarlier, messageItem: MessageItem,
        transcriptProcess: TranscriptProcess, runStatus: RunStatus, permissionCard: PermissionCard, goalStatus: GoalStatus,
        sessionTriggers: SessionTriggers, composerDraftDetails: ComposerDraftDetails, composerField: ComposerField,
        attachmentAction: AttachmentAction, queueAction: QueueAction, permissionMode: PermissionModeControl,
        conversationDirectory: DirectoryPicker, turnStyle: TurnStyleControl, contextMeter: ContextMeter, sendAction: SendAction,
      } = panels as Required<typeof panels>
      const TranscriptNavigation = useTranscriptNavigationView()
      const ExecutionStep = useExecutionStepView()
      const QueuedMessage = useQueuedMessageView()
      const SessionQueue = useSessionQueueView()
      const ModelConfiguration = useModelConfigurationView()
      const host = ref<HTMLElement>()
      const extrasTarget = shallowRef<HTMLElement>()
      const editorTarget = shallowRef<HTMLElement>()
      const layout: Pick<WorkspaceLayout, 'bindRoot' | 'bindScroll' | 'bindExtras' | 'bindEditor' | 'rememberPosition' | 'dragOver' | 'dragLeave' | 'drop'> = {
        bindRoot: element => { state.chatRoot.value = element ?? undefined },
        bindScroll: element => { state.scroller.value = element ?? undefined },
        bindExtras: element => { extrasTarget.value = element ?? undefined },
        bindEditor: element => { editorTarget.value = element ?? undefined },
        rememberPosition: state.rememberPosition, dragOver: state.onFileDragOver, dragLeave: state.onFileDragLeave, drop: state.onDrop,
      }
      const initialHistory = () => state.loadingHistory.value && !state.items.value.length
      watchPostEffect(() => {
        if (host.value) batch.set(host.value, <ChatWorkspace {...layout} height={state.visibleChatHeight.value}
          loading={initialHistory()} dragging={state.dragging.value} resized={state.composerHeight.value !== undefined} />)
      })
      onBeforeUnmount(() => { if (host.value) batch.remove(host.value) })

      function message(key: string, item: DisplayItem, topLevel = false) {
        const execution = topLevel ? state.turnExecutions.value.get(item.key) : undefined
        return h(MessageItem, {
          key, item, copyable: !props.readonly, copying: state.copyingQuestion.value, actions: props.messageActions,
          onCopyQuestion: () => state.copyQuestion(item), onAction: (id: string) => state.messageAction(id, item),
          onActionDrag: (id: string, event: DragEvent) => state.dragMessageAction(id, item, event),
          onActionDragEnd: () => emit('messageActionDrag', null), onMetadata: () => state.adoptIds(state.sessionId.value), onQuote: state.quoteMessage,
          ...(topLevel && { turnEnd: state.turnEnds.value.has(item.key), modelLabel: state.turnModels.value.get(item.key),
            executionLabel: execution?.title, executionSummary: execution?.label, running: state.running.value }),
        })
      }

      function welcome() {
        const cwd = ['工作目录 ', h('code', state.workdir.value)]
        const description = state.ai === 'codex' ? [...cwd, '。与 Codex 桌面应用共用会话：那边的会话在这里能看到、能接着聊；另外可以用灵网工具直接联系其他设备。']
          : state.ai === 'dsh' ? [...cwd, '。与 dsh 网页版共用会话（', h('code', '~/.dsh/sessions'), '），权限、技能按 dsh 自己的设置；另外可以用灵网工具直接联系其他设备。']
            : [...cwd, '，加载本机的 CLAUDE.md、设置、技能与 MCP，与在终端中运行 ', h('code', 'claude'), ' 一致；另外可以用灵网工具直接联系其他设备。']
        return h('div', { class: 'welcome' }, [h('h2', `本机 ${props.info.label}`), h('p', description)])
      }

      const transcript = () => [
        initialHistory() ? h(HistoryLoading) : null,
        h(TranscriptNavigation, { scroller: state.paneActive.value ? state.scroller.value : undefined }),
        state.historyStart.value > 0 ? h(HistoryEarlier, { busy: state.loadingEarlier.value,
          remaining: state.historyRemainingTurns.value, active: state.paneActive.value, onLoad: state.loadEarlier }) : null,
        !state.sessionId.value && !state.items.value.length && !state.running.value ? welcome() : null,
        ...state.blocks.value.map(block => {
          if ('steps' in block) return h(TranscriptProcess, { key: block.key, label: block.label,
            open: state.openProcesses.value.has(block.key), onToggle: () => state.toggleProcess(block.key) }, {
            default: () => block.steps.map(step => 'steps' in step
              ? h(ExecutionStep, { key: step.key, steps: step.steps }) : message(step.key, step.item)),
          })
          if ('run' in block) return h(ExecutionStep, { key: block.key, steps: block.run })
          return message(block.key, block.item, true)
        }),
        state.running.value && (!state.permissions.value.length || !props.readonly) ? h(RunStatus, {
          showProgress: !state.permissions.value.length, progress: state.progressLine.value, readonly: props.readonly,
          stopping: state.stopping.value, active: state.paneActive.value, onStop: state.stop,
        }) : null,
      ]

      function extras() {
        const { ai, sessionId, paneActive } = state
        const goal = state.goal.value
        return [
          ...state.permissions.value.map(request => h(PermissionCard, {
            key: request.request_id, request, busy: state.answering.value, harnessLabel: props.info.label,
            onAnswer: (reply: Parameters<typeof state.answer>[1]) => state.answer(request, reply),
          })),
          goal ? h(GoalStatus, {
            goal, label: state.GOAL_STATUS[goal.status] ?? goal.status, tip: state.goalTip.value,
            tokens: goal.tokens_used ? formatChineseCompactNumber(goal.tokens_used) : undefined,
            running: state.running.value, readonly: props.readonly, busy: state.managingGoal.value,
            active: paneActive.value, onManage: state.manageGoal,
          }) : null,
          h('div', { class: 'queue' }, [
            h(SessionQueue, {
              key: sessionId.value || 'new', ai, session: sessionId.value || '', items: state.queued.value,
              'onUpdate:items': (items: typeof state.queued.value) => { state.queued.value = items },
              paused: state.queuePaused.value, readonly: props.readonly, active: paneActive.value,
              manualPaused: state.queueManualPaused.value, autoRecovery: state.queueAutoRecovery.value,
              failedTurn: !!props.info.capabilities?.completion_barrier && state.queueFailedTurn.value,
              barrierId: state.queueBarrierId.value, modelLabels: state.queueModelLabels.value, resourceLabels: state.resourceLabels.value,
              canGuide: true, plan: state.queuePlan.value, auto: state.autoplan.value, onChanged: state.onQueueChanged,
              onControl: state.addQueueControl, onPlan: state.startPlan, onDismiss: state.dismissPlan, onAuto: state.setAutoplan,
            }),
            state.localQueued.value.length ? h('div', { class: 'local-queue' }, state.localDisplayItems.value.map(item => h(QueuedMessage, {
              key: item.id, item, editable: item.phase !== 'submitting' && (!item.run_id || !!item.error), canEdit: false, canRetry: !!item.error,
              status: item.error ? '未能发送' : item.retry_at ? '等待重试' : item.phase === 'accepted' ? '等待接收' : item.phase === 'submitting' ? '提交中' : '待发送',
              statusTip: item.error || item.detail || '消息已保存在浏览器待发队列', held: true,
              onRemove: () => state.removeLocal(item.id), onRetry: () => state.retryLocal(item.id),
            }))) : null,
            sessionId.value ? h(SessionTriggers, { key: `${ai}:${sessionId.value}`, ref: state.sessionTriggers, ai,
              session: sessionId.value, readonly: props.readonly, active: paneActive.value }) : null,
          ]),
          state.mobileSuggestion.value || state.draftQuotes.value.length || state.draftAttachments.value.length ? h(ComposerDraftDetails, {
            key: sessionId.value || '', suggestion: state.mobileSuggestion.value, quotes: state.draftQuotes.value, attachments: state.draftAttachments.value,
            active: paneActive.value, readonly: props.readonly, onFillSuggestion: state.fillSuggestion, onRemoveQuote: state.removeDraftQuote,
            onRemoveAttachment: state.removeDraftAttachment, onRetryAttachment: state.retryDraftAttachment,
          }) : null,
        ]
      }

      function editor() {
        const { sessionId, paneActive, running, cwdLocked, settingsReady, catalogReady, model } = state
        const usage = state.contextUsage.value
        return [
          h(ComposerField, { bindings: state.composerFieldBindings, disabled: state.restoringDraft.value,
            readonly: props.readonly, placeholder: state.composerPlaceholder.value }),
          h('div', { class: 'composer-controls' }, [
            h('div', { class: 'composer-toolbar', ref: state.composerToolbar }, [
              h(AttachmentAction, { key: `attachment:${sessionId.value || ''}`, narrow: state.narrow, readonly: props.readonly,
                active: paneActive.value, onFiles: state.addFiles }),
              sessionId.value ? h(QueueAction, { key: `queue:${sessionId.value}`, readonly: props.readonly,
                active: paneActive.value, onAction: state.appendQueueItem }) : null,
              settingsReady.value ? h(PermissionModeControl, { value: state.permissionMode.value, options: state.modeOptions.value,
                danger: state.DANGER_MODES.has(state.permissionMode.value), onChange: state.changeMode }) : null,
              h(DirectoryPicker, { key: sessionId.value || '', path: state.workdir.value, readonly: cwdLocked.value || running.value,
                note: cwdLocked.value ? '此会话的目录固定，换目录请新建会话' : running.value ? '本轮完成后可以更换目录' : '', onPick: state.applyCwd }),
              h(TurnStyleControl, { modelValue: state.turnStyle.value, scope: state.styleScope.value,
                'onUpdate:modelValue': (value: typeof state.turnStyle.value) => { state.turnStyle.value = value },
                'onUpdate:scope': (value: typeof state.styleScope.value) => { state.styleScope.value = value } }),
              state.models.value.length || state.channels.value.length || state.channelsLoading.value || state.channelsError.value ? h('div', { class: 'model-picks' }, [
                usage ? h(ContextMeter, { used: usage.used, window: usage.window }) : null,
                settingsReady.value && catalogReady.value && (sessionId.value || state.preferencesSettled.value) ? h(ModelConfiguration, {
                  channels: state.channels.value, resource: state.resource.value, auto: state.autoChannels.value[model.value] ?? '',
                  model: model.value, labels: state.modelLabels.value, loading: state.channelsLoading.value, error: state.channelsError.value,
                  ai: state.ai, session: sessionId.value || state.combinationDraft, revision: state.combinationRevision.value,
                  effort: state.effort.value, efforts: state.effortOptions.value, onPick: state.pickChannel,
                  onEffort: state.changeEffort, onRefresh: () => state.loadChannels(true),
                }) : null,
              ]) : null,
            ]),
            h(SendAction, { available: state.canSubmit.value, tooltip: state.sendTooltip.value, active: paneActive.value, onSubmit: state.submit }),
          ]),
        ]
      }

      return () => [
        h('div', { ref: host, style: 'display: contents' }),
        state.scroller.value ? createVNode(Teleport, { key: 'transcript', to: state.scroller.value }, transcript()) : null,
        extrasTarget.value ? createVNode(Teleport, { key: 'extras', to: extrasTarget.value }, extras()) : null,
        editorTarget.value ? createVNode(Teleport, { key: 'editor', to: editorTarget.value }, editor()) : null,
      ]
    },
  })
}
