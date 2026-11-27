import React, { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { formatSize } from '@lingnet/messageFormat'
import { previewType } from '@lingnet/chat/localFiles'
import { createMessageItem, type MessageItemEmit, type MessageItemProps, type MessageItemPorts, type MessageExcerpts } from '@lingnet/chat/messageItemState'
import { priceDetails } from '@lingnet/chat/tokenUsage'
import './lingnetMessageItem.css'

const Feedback = lazy(() => import('./LingnetMessageFeedback'))
const Menu = lazy(() => import('./LingnetMessageMenu'))
const ImagePreview = lazy(() => import('./LingnetMessageImagePreview'))
const ImageViewer = lazy(() => import('./LingnetMessageImageViewer'))
const Metrics = lazy(() => import('./LingnetMessageMetrics'))
const Markdown = lazy(() => import('@/components/rich-text/LingnetMarkdownContent'))
const Execution = lazy(() => import('./LingnetExecutionStep'))
const Failure = lazy(() => import('./LingnetTranscriptChrome').then(module => ({ default: module.LingnetMessageFailure })))

type Controller = ReturnType<typeof createMessageItem>
type MessageView = ReturnType<Controller['readView']>

function feedbackBar(model: Controller, view: MessageView, context: MessageContext, role: 'user' | 'assistant', after: ReactNode) {
  const { api, feedback, signal, active, isActive, errorMessage } = context
  return <div className="lingnet-message-feedback-host">
    <Suspense fallback={null}>
      <Feedback state={feedback} mid={view.mid} getMessageId={model.messageId}
        signal={signal} active={active} isActive={isActive} api={api} role={role} errorMessage={errorMessage}
        before={view.meta ? <span className="meta">{view.meta}</span> : null} after={after} />
    </Suspense>
  </div>
}

function renderMessage(props: MessageItemProps, model: Controller, view: MessageView, context: MessageContext, emit: MessageItemEmit) {
  const { signal, active, isActive } = context
  const item = props.item
  const prompt = view.user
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
  const messageId = view.quoteMessage?.messageId
  if (prompt) {
    const loose = view.looseImages
    function preview(src: string, index: number, label?: string) {
      return <span className="lingnet-message-image-host" key={index}>
        <Suspense fallback={null}>
          <ImagePreview src={src} index={index} label={label} active={active}
            open={() => { if (isActive()) model.view(index) }} loaded={model.imageLoaded} />
        </Suspense>
      </span>
    }
    const images = view.questionImages.map(size => size && { ...size })
    const files = prompt.files.length
    return <div className="lingnet-message-item msg user-msg" data-context-menu-native="" data-at={view.userTs}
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
        {prompt.text && <div className="user-bubble" data-ts={view.userTs}><div className="user-text">
          {view.pieces.map((piece, index) => <React.Fragment key={index}>
            {'image' in piece ? preview(prompt.images[piece.image]!, piece.image, piece.label) : piece.text}
          </React.Fragment>)}
        </div></div>}
        <div className="foot end">{feedbackBar(model, view, context, 'user', <>
          <span className="lingnet-message-metric-host"><Suspense fallback={null}>
            <Metrics active={active} metrics={{ kind: 'question', text: prompt.text, files, images }} />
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
    const price = view.priceLabel
    const detail = price ? priceDetails(item.tokens, item.cost) : undefined
    const reply = view.replyLabel
    return <div className={`lingnet-message-item assistant${props.turnEnd ? ' msg' : ''}`} data-context-menu-native=""
      tabIndex={props.turnEnd ? 0 : undefined} data-at={item.ts || undefined} data-message-id={messageId} {...events}>
      <div ref={model.attachAnswer} onClick={event => void model.onAnswerClick(event.nativeEvent)}>
        <div className="lingnet-message-markdown-host"><Suspense fallback={null}>
          <Markdown text={item.text} live={!!item.live} localFiles />
        </Suspense></div>
      </div>
      {props.turnEnd && <div className="foot">{feedbackBar(model, view, context, 'assistant', <>
        {reply && <span className="reply-model" title={view.modelHint || undefined} onMouseEnter={model.showModelHint}>{reply}</span>}
        {price && detail && <span className="lingnet-message-metric-host"><Suspense fallback={null}>
          <Metrics active={active} metrics={{ kind: 'price', label: price, detail }} />
        </Suspense></span>}
        {!item.live && view.inlineActions.map(action => <button type="button" key={action.id} className="message-action"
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

interface MessageContext extends Pick<MessageItemPorts, 'api' | 'feedback' | 'uiFeedback' | 'errorMessage' | 'isActive'> {
  signal: AbortSignal
  active: boolean
}

interface Props extends Omit<MessageContext, 'isActive'> {
  message: MessageItemProps
  excerpts: MessageExcerpts | null
  emit?: MessageItemEmit
}

export default function LingnetMessageItem({ message, api, uiFeedback, feedback, excerpts, active, signal, errorMessage, emit }: Props) {
  const current = useRef({ message, excerpts, active, emit })
  const attached = useRef(false)
  const isActive = () => attached.current && current.current.active && !signal.aborted
  const dispatch: MessageItemEmit = (...event) => { if (isActive()) current.current.emit?.(...event) }
  const [model] = useState(() => createMessageItem(() => current.current.message, dispatch, {
    api, feedback, uiFeedback, errorMessage, isActive, excerpts: () => current.current.excerpts,
  }))
  const revision = useSyncExternalStore(model.subscribe, model.getRevision)
  const view = useMemo(() => {
    void revision
    return model.readView(message, excerpts)
  }, [message, excerpts, model, revision])
  useLayoutEffect(() => { current.current = { message, excerpts, active, emit } })
  useLayoutEffect(() => {
    attached.current = true
    const stop = model.start()
    return () => { attached.current = false; stop() }
  }, [model])
  useLayoutEffect(() => {
    if (active) model.recoverReplyImages()
    else model.deactivate()
  }, [active, model])
  const context = { api, feedback, uiFeedback, signal, active, isActive, errorMessage }
  const { menuTarget, viewing, viewerUrls, copyingImage, menuItems } = view
  return <>
    {renderMessage(message, model, view, context, dispatch)}
    <Suspense fallback={null}>
      {viewing >= 0 && <ImageViewer images={viewerUrls} first={viewing} copying={copyingImage}
        close={model.closeViewer}
        copy={index => { if (isActive()) model.copyViewerImage(index) }}
        download={index => { if (isActive()) model.saveImage(index) }}
        menu={event => { if (isActive()) model.openImageMenu(event) }} />}
      {menuTarget && <Menu target={menuTarget} items={menuItems} close={model.closeMenu}
        choose={command => { if (isActive()) model.chooseMenu(menuTarget.kind, command) }} />}
    </Suspense>
  </>
}
