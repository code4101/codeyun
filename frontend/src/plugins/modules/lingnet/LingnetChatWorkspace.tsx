import React, { lazy, Suspense, useCallback, type CSSProperties, type ReactNode } from 'react'
import type { LingnetApi, PermissionMode } from '@lingnet/apiClient'
import type { ChatSessionEnvironment, ChatViewEmit, ChatViewProps, createChatSession } from '@lingnet/chat/chatSessionController'
import type { DisplayItem } from '@lingnet/chat/display'
import type { MessageExcerpts, MessageItemEvent } from '@lingnet/chat/messageItemState'
import type { Block, RunStep } from '@lingnet/chat/transcript'
import { requestErrorMessage } from '@lingnet/requestError'
import { formatChineseCompactNumber } from '@lingnet/numberFormat'
import type { LingnetUiFeedback } from '@lingnet/uiFeedbackTypes'
import { LingnetTranscriptRows, TranscriptLoading, TranscriptRail } from './LingnetTranscriptRows'
import './lingnetChatWorkspace.css'

const ComposerField = lazy(() => import('./LingnetComposerField'))
const ComposerDraft = lazy(() => import('./LingnetComposerDraft'))
const AttachmentAction = lazy(() => import('./LingnetComposerActions').then(module => ({ default: module.LingnetAttachmentAction })))
const QueueAction = lazy(() => import('./LingnetComposerActions').then(module => ({ default: module.LingnetQueueAction })))
const SendAction = lazy(() => import('./LingnetComposerActions').then(module => ({ default: module.LingnetSendAction })))
const PermissionModeControl = lazy(() => import('./LingnetPermissionMode'))
const DirectoryPicker = lazy(() => import('./LingnetConversationDirectory'))
const TurnStyleControl = lazy(() => import('./LingnetTurnStyle'))
const ContextMeter = lazy(() => import('./LingnetContextMeter'))
const ModelConfiguration = lazy(() => import('./LingnetModelConfiguration'))
const PermissionCard = lazy(() => import('./LingnetPermissionCard'))
const GoalStatus = lazy(() => import('./LingnetConversationStatus').then(module => ({ default: module.LingnetGoalStatus })))
const SessionQueue = lazy(() => import('./LingnetSessionQueue'))
const QueuedMessage = lazy(() => import('./LingnetQueuedMessage'))
const SessionTriggers = lazy(() => import('./LingnetSessionTriggers'))
const ignore = () => {}

const HistoryEarlier = lazy(() => import('./LingnetTranscriptChrome').then(module => ({ default: module.LingnetHistoryEarlier })))
const RunStatus = lazy(() => import('./LingnetConversationStatus').then(module => ({ default: module.LingnetRunStatus })))

function snapshotStep(step: RunStep): RunStep {
  if (step.kind === 'thinking') return { ...step }
  return { ...step, input: { ...step.input }, result: step.result && { ...step.result } }
}

function snapshotItem(item: DisplayItem): DisplayItem {
  if (item.kind === 'tool') return snapshotStep(item)
  if (item.kind === 'user') return { ...item, images: item.images?.slice(), files: item.files?.map(file => ({ ...file })) }
  return { ...item }
}

function snapshotBlock(block: Block): Block {
  if ('run' in block) return { ...block, run: block.run.map(snapshotStep) }
  if ('steps' in block) return { ...block, steps: block.steps.map(step => 'steps' in step
    ? { ...step, steps: step.steps.map(snapshotStep) }
    : { ...step, item: snapshotItem(step.item) }) }
  return { ...block, item: snapshotItem(block.item) }
}

type Bind = (element: HTMLElement | null) => void
interface WorkspaceLayout {
  height?: number
  loading: boolean
  dragging: boolean
  resized: boolean
  transcript: ReactNode
  extras: ReactNode
  editor: ReactNode
  bindRoot: Bind
  bindScroll: Bind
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
      <div ref={attachScroll} className={props.loading ? 'messages loading-history' : 'messages'}>{props.transcript}</div>
      <footer ref={attachComposer} className={props.dragging ? 'composer dragging' : 'composer'}>
        <div className="composer-extras">{props.extras}</div>
        <div className={props.resized ? 'composer-editor resized' : 'composer-editor'}>{props.editor}</div>
      </footer>
    </section>
  </div>
}

export function createChatWorkspace(
  props: Readonly<ChatViewProps>,
  state: ReturnType<typeof createChatSession>,
  environment: Pick<ChatSessionEnvironment, 'ref' | 'computed' | 'watch'>,
  view: { api: LingnetApi; uiFeedback: LingnetUiFeedback; signal: AbortSignal; getUserId: () => number | undefined;
    excerpts?: () => MessageExcerpts | null; emit: ChatViewEmit },
) {
  const { ref, computed, watch } = environment
  const { api, uiFeedback, signal, getUserId, excerpts, emit } = view
  const blocks = computed(() => state.blocks.value.map(snapshotBlock))
  const openProcesses = computed(() => new Set(state.openProcesses.value))
  const messageOptions = computed(() => ({
    copyable: !props.readonly, copying: state.copyingQuestion.value, actions: props.messageActions?.map(action => ({ ...action })),
  }))
  let disposed = false
  function isCurrent(sessionId: typeof state.sessionId.value) {
    return !disposed && !signal.aborted && state.paneActive.value && state.sessionId.value === sessionId
  }
  const canWrite = (sessionId: typeof state.sessionId.value) => isCurrent(sessionId) && !props.readonly
  const createTriggerRequest = ref(0)
  const stopTriggerWatch = watch(state.sessionId, id => {
    createTriggerRequest.value = 0
    state.sessionTriggers.value = id ? { create: () => { if (canWrite(id)) createTriggerRequest.value++ } } : undefined
  }, { immediate: true, flush: 'sync' })
  const messageDispatch = computed(() => {
    const sessionId = state.sessionId.value
    return (snapshot: DisplayItem, ...event: MessageItemEvent) => {
      if (!isCurrent(sessionId)) return
      const item = state.items.value.find(row => row.key === snapshot.key)
      if (!item) return
      switch (event[0]) {
        case 'metadata': void state.adoptIds(sessionId); break
        case 'copyQuestion': if (!props.readonly) void state.copyQuestion(item); break
        case 'action': state.messageAction(event[1], item); break
        case 'actionDrag': state.dragMessageAction(event[1], item, event[2]); break
        case 'actionDragEnd': emit('messageActionDrag', null); break
        case 'quote': state.quoteMessage(event[1]); break
      }
    }
  })
  const bindToolbar: Bind = element => { state.composerToolbar.value = element ?? undefined }
  const layout: Pick<WorkspaceLayout, 'bindRoot' | 'bindScroll' | 'rememberPosition' | 'dragOver' | 'dragLeave' | 'drop'> = {
    bindRoot: element => { state.chatRoot.value = element ?? undefined },
    bindScroll: element => { state.scroller.value = element ?? undefined },
    rememberPosition: state.rememberPosition, dragOver: state.onFileDragOver, dragLeave: state.onFileDragLeave, drop: state.onDrop,
  }
  const initialHistory = () => state.loadingHistory.value && !state.items.value.length

  function welcome() {
    const description = state.ai === 'codex' ? '。与 Codex 桌面应用共用会话：那边的会话在这里能看到、能接着聊；另外可以用灵网工具直接联系其他设备。'
      : state.ai === 'dsh' ? <>。与 dsh 网页版共用会话（<code>~/.dsh/sessions</code>），权限、技能按 dsh 自己的设置。</>
        : <>，加载本机的 CLAUDE.md、设置、技能与 MCP，与在终端中运行 <code>claude</code> 一致；另外可以用灵网工具直接联系其他设备。</>
    return <div className="welcome"><h2>本机 {props.info.label}</h2><p>工作目录 <code>{state.workdir.value}</code>{description}</p></div>
  }

  function transcript() {
    const active = state.paneActive.value
    const sessionId = state.sessionId.value
    const running = state.running.value
    return <>
      {initialHistory() && <TranscriptLoading />}
      <TranscriptRail scroller={active ? state.scroller.value : undefined} signal={signal} />
      {state.historyStart.value > 0 && <div className="lingnet-history-earlier-host"><Suspense fallback={null}>
        <HistoryEarlier busy={state.loadingEarlier.value} remaining={state.historyRemainingTurns.value}
          load={() => { if (isCurrent(sessionId)) void state.loadEarlier() }} />
      </Suspense></div>}
      {!sessionId && !state.items.value.length && !running && welcome()}
      <LingnetTranscriptRows api={api} uiFeedback={uiFeedback} feedback={state.feedback} excerpts={excerpts?.() ?? null}
        signal={signal} active={active} blocks={blocks.value} openProcesses={openProcesses.value} running={running}
        turnEnds={state.turnEnds.value} turnModels={state.turnModels.value} turnExecutions={state.turnExecutions.value}
        messageOptions={messageOptions.value} onMessage={messageDispatch.value} toggleProcess={state.toggleProcess} errorMessage={requestErrorMessage} />
      {running && (!state.permissions.value.length || !props.readonly) && <div className="lingnet-run-status-host"><Suspense fallback={null}>
        <RunStatus showProgress={!state.permissions.value.length} progress={state.progressLine.value} readonly={!!props.readonly}
          stopping={state.stopping.value} stop={() => { if (isCurrent(sessionId) && !props.readonly) void state.stop() }} />
      </Suspense></div>}
    </>
  }

  function extras() {
    const { ai } = state
    const id = state.sessionId.value
    const active = state.paneActive.value
    const readonly = !!props.readonly
    const goal = state.goal.value
    const plan = state.queuePlan.value
    const recovery = state.queueAutoRecovery.value
    const suggestion = state.mobileSuggestion.value
    const quotes = state.draftQuotes.value.map(quote => ({ ...quote }))
    const attachments = state.draftAttachments.value.map(item => ({ ...item }))
    return <>
      {state.permissions.value.map(request => <div key={request.request_id} className="lingnet-permission-host"><Suspense fallback={null}>
        <PermissionCard request={{ ...request }} busy={state.answering.value || readonly} harnessLabel={props.info.label}
          onAnswer={reply => { if (canWrite(id) && !state.answering.value) void state.answer(request, reply) }} />
      </Suspense></div>)}
      {goal && <div className="lingnet-goal-host"><Suspense fallback={null}>
        <GoalStatus goal={{ ...goal }} label={state.GOAL_STATUS[goal.status] ?? goal.status} tip={state.goalTip.value}
          tokens={goal.tokens_used ? formatChineseCompactNumber(goal.tokens_used) : undefined}
          running={state.running.value} readonly={readonly} busy={state.managingGoal.value}
          manage={action => { if (canWrite(id)) void state.manageGoal(action) }} />
      </Suspense></div>}
      <div className="queue">
        <div className="lingnet-session-queue-host"><Suspense fallback={null}>
          <SessionQueue key={JSON.stringify([ai, id])} ai={ai} session={id || ''} api={api} signal={signal} errorMessage={requestErrorMessage}
            items={state.queued.value.map(item => ({ ...item, control: { ...item.control },
              attachments: item.attachments.map(file => ({ ...file })), comments: item.comments?.map(comment => ({ ...comment })) }))}
            readonly={readonly} active={active} paused={state.queuePaused.value} manualPaused={state.queueManualPaused.value}
            autoRecovery={recovery && { ...recovery }} failedTurn={!!props.info.capabilities?.completion_barrier && state.queueFailedTurn.value}
            barrierId={state.queueBarrierId.value} modelLabels={state.queueModelLabels.value} resourceLabels={state.resourceLabels.value}
            canGuide plan={plan && { ...plan, reasons: { ...plan.reasons },
              parallel: plan.parallel?.map(row => ({ ...row, texts: [...row.texts] })) }} auto={state.autoplan.value}
            replace={items => { if (canWrite(id)) state.queued.value = items }}
            changed={result => { if (isCurrent(id)) state.onQueueChanged(result) }}
            addControl={request => { if (canWrite(id)) state.addQueueControl(request) }}
            startPlan={() => { if (canWrite(id)) void state.startPlan() }}
            dismissPlan={() => { if (canWrite(id)) void state.dismissPlan() }}
            setAuto={on => { if (canWrite(id)) void state.setAutoplan(on) }} />
        </Suspense></div>
        {state.localQueued.value.length > 0 && <div className="local-queue">
          {state.localDisplayItems.value.map(item => <div key={item.id} className="queued lingnet-queued-row">
            <div className="lingnet-queue-react-host"><Suspense fallback={null}>
              <QueuedMessage item={{ ...item, attachments: item.attachments.map(file => ({ ...file })) }} api={api} signal={signal}
                editable={!readonly && item.phase !== 'submitting' && (!item.run_id || !!item.error)} canEdit={false} canRetry={!!item.error}
                status={item.error ? '未能发送' : item.retry_at ? '等待重试' : item.phase === 'accepted' ? '等待接收' : item.phase === 'submitting' ? '提交中' : '待发送'}
                statusTip={item.error || item.detail || '消息已保存在浏览器待发队列'} held
                remove={() => { if (canWrite(id)) state.removeLocal(item.id) }}
                retry={() => { if (canWrite(id)) void state.retryLocal(item.id) }}
                edit={ignore} save={ignore} keydown={ignore} change={ignore} guide={ignore} setFiles={ignore}
                filesBusy={ignore} startDrag={ignore} />
            </Suspense></div>
          </div>)}
        </div>}
        {id && <div key={JSON.stringify([ai, id])} className="lingnet-session-triggers-host"><Suspense fallback={null}>
          <SessionTriggers ai={ai} session={id} readonly={readonly} active={active} api={api} signal={signal}
            createRequest={createTriggerRequest.value} errorMessage={requestErrorMessage} />
        </Suspense></div>}
      </div>
      {(suggestion || quotes.length > 0 || attachments.length > 0) &&
        <div key={id || ''} className="lingnet-composer-draft-host"><Suspense fallback={null}>
          <ComposerDraft suggestion={suggestion} quotes={quotes} attachments={attachments} active={active} readonly={readonly} signal={signal}
            fillSuggestion={() => { if (canWrite(id)) state.fillSuggestion() }}
            removeQuote={key => { if (canWrite(id)) state.removeDraftQuote(key) }}
            removeAttachment={key => { if (canWrite(id)) state.removeDraftAttachment(key) }}
            retryAttachment={key => { if (canWrite(id)) state.retryDraftAttachment(key) }} />
        </Suspense></div>}
    </>
  }

  function editor() {
    const { ai } = state
    const id = state.sessionId.value
    const active = state.paneActive.value
    const readonly = !!props.readonly
    const running = state.running.value
    const cwdLocked = state.cwdLocked.value
    const settingsReady = state.settingsReady.value
    const usage = state.contextUsage.value
    const model = state.model.value
    const modeOptions = state.modeOptions.value
    const permissionMode = state.permissionMode.value
    return <>
      <div className="lingnet-composer-field-host"><Suspense fallback={null}>
        <ComposerField bindings={state.composerFieldBindings} disabled={state.restoringDraft.value}
          readonly={readonly} placeholder={state.composerPlaceholder.value} />
      </Suspense></div>
      <div className="composer-controls">
        <div ref={bindToolbar} className="composer-toolbar">
          <span key={`attachment:${id || ''}`} className="lingnet-composer-action-host"><Suspense fallback={null}>
            <AttachmentAction narrow={state.narrow} readonly={readonly} active={active}
              onFiles={files => { if (canWrite(id)) void state.addFiles(files) }} />
          </Suspense></span>
          {id && <span key={`queue:${id}`} className="lingnet-composer-action-host"><Suspense fallback={null}>
            <QueueAction readonly={readonly} active={active} onAction={kind => { if (canWrite(id)) state.appendQueueItem(kind) }} />
          </Suspense></span>}
          {settingsReady && <div className="lingnet-composer-control-host lingnet-permission-mode-host"><Suspense fallback={null}>
            <PermissionModeControl value={permissionMode} options={modeOptions} danger={state.DANGER_MODES.has(permissionMode)} disabled={!active || readonly}
              onChange={value => { if (canWrite(id) && state.modeOptions.value.some(([mode]) => mode === value)) state.changeMode(value as PermissionMode) }} />
          </Suspense></div>}
          <div key={id || ''} className="lingnet-cwd-host"><Suspense fallback={null}>
            <DirectoryPicker api={api} signal={signal} getUserId={getUserId} path={state.workdir.value}
              readonly={cwdLocked || running || readonly}
              note={cwdLocked ? '此会话的目录固定，换目录请新建会话' : running ? '本轮完成后可以更换目录' : ''}
              onPick={path => { if (canWrite(id)) state.applyCwd(path) }} />
          </Suspense></div>
          <div className="lingnet-turn-style-host"><Suspense fallback={null}>
            <TurnStyleControl value={{ ...state.turnStyle.value }} scope={state.styleScope.value}
              change={value => { if (canWrite(id)) state.turnStyle.value = value }}
              changeScope={scope => { if (canWrite(id)) state.styleScope.value = scope }} />
          </Suspense></div>
          {(state.models.value.length > 0 || state.channels.value.length > 0 || state.channelsLoading.value || state.channelsError.value) &&
            <div className="model-picks">
              {usage && <div className="lingnet-composer-control-host"><Suspense fallback={null}><ContextMeter used={usage.used} window={usage.window} /></Suspense></div>}
              {settingsReady && state.catalogReady.value && (id || state.preferencesSettled.value) &&
                <span key={JSON.stringify([ai, id || state.combinationDraft])} className="lingnet-model-config-host"><Suspense fallback={null}>
                  <ModelConfiguration api={api} signal={signal} ai={ai} session={id || state.combinationDraft} mode="live"
                    channels={state.channels.value.map(channel => ({
                      ...channel, families: channel.families.map(family => ({ ...family, models: [...family.models] })),
                      availability: channel.availability && { ...channel.availability },
                    }))} resource={state.resource.value} auto={state.autoChannels.value[model] ?? ''}
                    model={model} labels={{ ...state.modelLabels.value }} loading={state.channelsLoading.value} error={state.channelsError.value}
                    revision={state.combinationRevision.value} effort={state.effort.value} efforts={[...state.effortOptions.value]}
                    disabled={!active || readonly}
                    onPick={(resource, nextModel, source) => { if (canWrite(id)) state.pickChannel(resource, nextModel, source) }}
                    onEffort={value => { if (canWrite(id)) void state.changeEffort(value) }}
                    onRefresh={() => { if (isCurrent(id)) void state.loadChannels(true) }} />
                </Suspense></span>}
            </div>}
        </div>
        <span className="lingnet-composer-action-host"><Suspense fallback={null}>
          <SendAction available={state.canSubmit.value} title={state.sendTooltip.value}
            onSubmit={() => { if (canWrite(id)) void state.submit() }} />
        </Suspense></span>
      </div>
    </>
  }

  return {
    render: () => <ChatWorkspace {...layout} height={state.visibleChatHeight.value}
      loading={initialHistory()} dragging={state.dragging.value} resized={state.composerHeight.value !== undefined}
      transcript={transcript()} extras={extras()} editor={editor()} />,
    dispose() {
      disposed = true
      stopTriggerWatch()
      state.sessionTriggers.value = undefined
    },
  }
}
