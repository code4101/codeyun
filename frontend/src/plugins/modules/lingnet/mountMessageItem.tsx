import React, { lazy, Suspense, type ReactNode } from 'react'
import { defineComponent, h, onActivated, onBeforeUnmount, onDeactivated, ref, watchPostEffect, type PropType, type Ref } from 'vue'
import { formatSize } from '@lingnet/api'
import type { DisplayItem } from '@lingnet/chat/display'
import { previewType } from '@lingnet/chat/localFiles'
import { useMessageItem, type MessageItemEvents, type MessageItemProps } from '@lingnet/chat/messageItemController'
import type { MessageAction } from '@lingnet/chat/messageActions'
import { priceDetails } from '@lingnet/chat/tokenUsage'
import { requestErrorMessage } from '@lingnet/requestError'
import type { FeedbackInput } from '@lingnet/workspaceApi'
import { lingnetPortalBatch } from './lingnetPortalBatch'
import './lingnetMessageItem.css'

const Feedback = lazy(() => import('./LingnetMessageFeedback'))
const Menu = lazy(() => import('./LingnetMessageMenu'))
const ImagePreview = lazy(() => import('./LingnetMessageImagePreview'))
const ImageViewer = lazy(() => import('./LingnetMessageImageViewer'))
const Metrics = lazy(() => import('./LingnetMessageMetrics'))
const Markdown = lazy(() => import('@/components/rich-text/LingnetMarkdownContent'))
const Execution = lazy(() => import('./LingnetExecutionStep'))
const Failure = lazy(() => import('./LingnetTranscriptChrome').then(module => ({ default: module.LingnetMessageFailure })))

type Controller = ReturnType<typeof useMessageItem>
type Emit = <K extends keyof MessageItemEvents>(event: K, ...args: MessageItemEvents[K]) => void

function feedbackBar(model: Controller, signal: AbortSignal, active: Readonly<Ref<boolean>>, role: 'user' | 'assistant', after: ReactNode) {
  const feedback = model.feedback
  const mid = model.mid.value
  const session = feedback?.sessionId.value
  const records = mid ? feedback?.records.value.get(mid) ?? [] : []
  async function write(action: (id: string) => Promise<void>) {
    if (!feedback || !active.value || signal.aborted || !mid || !session || feedback.sessionId.value !== session || model.mid.value !== mid) {
      throw new Error('当前消息不可编辑')
    }
    await action(mid)
  }
  return <div className="lingnet-message-feedback-host">
    <Suspense fallback={null}>
      <Feedback key={JSON.stringify([session, mid, role])} signal={signal} active={active.value} enabled={!!(mid && session)}
        api={{ feedbackTags: model.api.feedbackTags, addFeedbackCategory: label => feedback!.addCategory(label) }}
        role={role} align={role === 'user' ? 'end' : 'start'}
        before={model.meta.value ? <span className="meta">{model.meta.value}</span> : null} after={after}
        records={records.map(record => ({ ...record, categories: [...record.categories], derived: [...record.derived] }))}
        categories={feedback?.categories.value.map(category => ({ ...category })) ?? []}
        starred={!!(mid && feedback?.starred.value.has(mid))} errorMessage={requestErrorMessage}
        save={(input: FeedbackInput, id?: string) => write(message => feedback!.save(message, input, id))}
        remove={id => write(message => feedback!.remove(message, id))}
        toggleStar={() => write(message => feedback!.toggleStar(message))} />
    </Suspense>
  </div>
}

function renderMessage(props: MessageItemProps, model: Controller, signal: AbortSignal, active: Readonly<Ref<boolean>>,
  emit: Emit, bindAnswer: (element: HTMLDivElement | null) => void) {
  const item = props.item
  const prompt = model.user.value
  const events: React.HTMLAttributes<HTMLDivElement> = {
    onTouchStart: event => model.touchMenu.touchstart(event.nativeEvent),
    onTouchMove: event => model.touchMenu.touchmove(event.nativeEvent),
    onTouchEnd: model.touchMenu.touchend,
    onTouchCancel: model.touchMenu.touchcancel,
    onClickCapture: model.holdMenu.onClickCapture,
    onContextMenu: event => {
      model.touchMenu.contextmenu(event.nativeEvent)
      model.openQuoteMenu(event)
    },
    onMouseEnter: model.requestMetadata,
    onFocus: model.requestMetadata,
  }
  const messageId = model.quoteMessage.value?.messageId
  if (prompt) {
    const loose = model.looseImages.value
    function preview(src: string, index: number, label?: string) {
      return <span className="lingnet-message-image-host" key={index}>
        <Suspense fallback={null}>
          <ImagePreview src={src} index={index} label={label} active={active.value}
            open={() => { if (active.value && !signal.aborted) model.view(index) }} loaded={model.imageLoaded} />
        </Suspense>
      </span>
    }
    const images = model.questionImages.value.map(size => size && { ...size })
    const files = prompt.files.length
    return <div className="lingnet-message-item msg user-msg" data-context-menu-native="" data-at={model.userTs.value}
      data-message-id={messageId} {...events}>
      {!!(loose.length || files) && <div className="attachments">
        {!!loose.length && <div className="thumbs">{loose.map(({ src, i }) => preview(src, i))}</div>}
        {!!files && <div className="files">{prompt.files.map(file => <div key={file.path} className="file-card">
          <button type="button" className="file-open" title={previewType(file.name) !== undefined ? '预览' : '下载'}
            onClick={() => void model.openFile(file)}>
            <span className="file-icon">📄</span><span className="file-name">{file.name}</span>
            <span className="file-size">{formatSize(file.size)}</span>
          </button>
          <button type="button" className="file-save" title="下载" onClick={() => void model.openFile(file, true)}>⤓</button>
        </div>)}</div>}
      </div>}
      <div className="user-col">
        {prompt.text && <div className="user-bubble" data-ts={model.userTs.value}><div className="user-text">
          {model.pieces.value.map((piece, index) => <React.Fragment key={index}>
            {'image' in piece ? preview(prompt.images[piece.image]!, piece.image, piece.label) : piece.text}
          </React.Fragment>)}
        </div></div>}
        <div className="foot end">{feedbackBar(model, signal, active, 'user', <>
          <span className="lingnet-message-metric-host"><Suspense fallback={null}>
            <Metrics active={active.value} metrics={{ kind: 'question', text: prompt.text, files, images }} />
          </Suspense></span>
          {props.copyable && item.kind === 'user' && <button type="button" className="copy-question" disabled={props.copying}
            aria-label="复制并修改提问" title="复制到输入框，修改后作为新提问发送" onClick={() => emit('copyQuestion')}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 4 5 5M4 20l5-1L21 7l-4-4L5 15z" /></svg>
          </button>}
          {item.kind === 'user' && item.steered && <span className="steered" title="运行中引导进这一轮的消息">↳ 引导</span>}
        </>)}</div>
      </div>
    </div>
  }
  if (item.kind === 'text') {
    const price = model.priceLabel.value
    const detail = price ? priceDetails(item.tokens, item.cost) : undefined
    const reply = model.replyLabel.value
    return <div className={`lingnet-message-item assistant${props.turnEnd ? ' msg' : ''}`} data-context-menu-native=""
      tabIndex={props.turnEnd ? 0 : undefined} data-at={item.ts || undefined} data-message-id={messageId} {...events}>
      <div ref={bindAnswer} onClick={event => void model.onAnswerClick(event.nativeEvent)}>
        <div className="lingnet-message-markdown-host"><Suspense fallback={null}>
          <Markdown text={item.text} live={!!item.live} localFiles />
        </Suspense></div>
      </div>
      {props.turnEnd && <div className="foot">{feedbackBar(model, signal, active, 'assistant', <>
        {reply && <span className="reply-model" title={model.modelHint.value || undefined} onMouseEnter={model.showModelHint}>{reply}</span>}
        {price && detail && <span className="lingnet-message-metric-host"><Suspense fallback={null}>
          <Metrics active={active.value} metrics={{ kind: 'price', label: price, detail }} />
        </Suspense></span>}
        {!item.live && model.inlineActions.value.map(action => <button type="button" key={action.id} className="message-action"
          aria-label={action.label} title={action.shortLabel || action.description ? [action.label, action.description].filter(Boolean).join('\n') : undefined}
          draggable={action.draggable || undefined} onDragStart={event => emit('actionDrag', action.id, event.nativeEvent)}
          onDragEnd={() => emit('actionDragEnd')} onClick={() => emit('action', action.id)}>{action.shortLabel || action.label}</button>)}
      </>)}</div>}
    </div>
  }
  if (item.kind === 'thinking' || item.kind === 'tool') {
    const step = item.kind === 'thinking' ? { ...item } : { ...item, input: { ...item.input }, result: item.result && { ...item.result } }
    return <div className="lingnet-message-item lingnet-execution-step-host"><Suspense fallback={null}>
      <Execution step={step} running={!!props.running} signal={signal} />
    </Suspense></div>
  }
  if (item.kind === 'result') return <div className={`lingnet-message-item result-line${item.error ? ' error' : ''}`}>{item.text}</div>
  if (item.kind === 'note') return <div className={['lingnet-message-item retry-line', item.retry && 'api-retry',
    item.gaveUp && 'retry-failed'].filter(Boolean).join(' ')} role={item.gaveUp ? 'alert' : undefined}>{item.text}</div>
  if (item.kind !== 'error') return null
  if (item.retry) return <div className="lingnet-message-item retry-line" title={item.text}>↻ {item.text}</div>
  if (item.notice) return <div className="lingnet-message-item retry-line">{item.text}</div>
  return <div className="lingnet-message-item lingnet-message-failure-host"><Suspense fallback={null}><Failure text={item.text} /></Suspense></div>
}

export function messageItemView(signal: AbortSignal) {
  const views = lingnetPortalBatch(signal)
  return defineComponent({
    props: {
      item: { type: Object as PropType<DisplayItem>, required: true },
      turnEnd: Boolean, modelLabel: String, executionLabel: String, executionSummary: String,
      running: Boolean, actions: Array as PropType<MessageAction[]>, copyable: Boolean, copying: Boolean,
    },
    emits: ['metadata', 'action', 'actionDrag', 'actionDragEnd', 'quote', 'copyQuestion'],
    setup(props, { emit }) {
      const host = ref<HTMLElement>()
      const active = ref(true)
      onActivated(() => { active.value = true })
      onDeactivated(() => { active.value = false })
      const dispatch: Emit = (event, ...args) => { if (active.value && !signal.aborted) emit(event, ...args) }
      const model = useMessageItem(props, dispatch)
      const bindAnswer = (element: HTMLDivElement | null) => { model.answerEl.value = element ?? undefined }
      watchPostEffect(() => {
        if (!host.value || signal.aborted) return
        const target = model.menuTarget.value
        const viewing = model.viewing.value
        views.set(host.value, <>
          {renderMessage(props, model, signal, active, dispatch, bindAnswer)}
          <Suspense fallback={null}>
            {viewing >= 0 && <ImageViewer images={[...model.viewerUrls.value]} first={viewing} copying={model.copyingImage.value}
              close={model.closeViewer}
              copy={index => { if (active.value && !signal.aborted) model.copyViewerImage(index) }}
              download={index => { if (active.value && !signal.aborted) model.saveImage(index) }}
              menu={event => { if (active.value && !signal.aborted) model.openImageMenu(event) }} />}
            {target && <Menu target={target} items={model.menuItems.value.map(item => ({ ...item }))}
              close={model.closeMenu} choose={command => {
                if (active.value && !signal.aborted) model.chooseMenu(target.kind, command)
              }} />}
          </Suspense>
        </>)
      })
      onBeforeUnmount(() => { if (host.value) views.remove(host.value) })
      return () => h('div', { ref: host, class: 'lingnet-message-host' })
    },
  })
}
