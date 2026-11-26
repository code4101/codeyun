import React, { useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import type { CodexThreadMessage } from '@/api/codexSessions'
import { useScrollTail } from '@/components/useScrollTail'
import type { AccountSession } from '@/features/account/accountSession'
import type { HistoryColors } from './historyColors'
import { type HistoryThread, threadKey } from './historyIndex'
import {
  buildCompactMessagePrefix, buildCompactMessageSummary, buildMessageRenderBlocks, extractPreferredSummaryText,
  formatCount, formatDateTime, formatMessageImageAlt, formatMessagePhase, formatMessageRole,
  formatSelectedSummaryMeta, summarizeMessageText,
} from './historyMessageModel'
import { useHistoryDetail, type HistoryImageRead } from './useHistoryDetail'

export interface HistoryMessageDetailProps {
  account: AccountSession
  selected: HistoryThread | null
  allDevices: boolean
  colors: HistoryColors
}

export default function HistoryMessageDetail({ account, selected, allDevices, colors }: HistoryMessageDetailProps) {
  const detail = useHistoryDetail(selected, account)
  const { data, loading, error, summary } = detail
  const thread = data?.thread
  return <article className="codex-pane codex-pane-detail" aria-busy={loading}>
    <header className="codex-pane-header codex-pane-header-detail">
      <div><span>消息</span><small>{formatCount(summary.length, ' 条')}</small></div>
      {loading && <div className="codex-detail-loading">读取中</div>}
    </header>
    {error ? <div className="codex-detail-error" role="alert">{error}</div>
      : thread && data ? <div className="codex-detail">
        <section className="codex-detail-summary">
          <div className="codex-detail-title-row">
            <h2 title={thread.title}>{thread.title}</h2>
            <div className="codex-detail-tags">
              <Tag>{thread.group_label}</Tag>
              {thread.group_secondary_label && <Tag tone="info">{thread.group_secondary_label}</Tag>}
              {thread.archived && <Tag tone="info">已归档</Tag>}
              {allDevices && selected?.source_device_name && <Tag tone="warning">{selected.source_device_name}</Tag>}
            </div>
          </div>
          <div className="codex-detail-meta-grid">
            <div className="codex-detail-meta"><span className="codex-detail-meta-label">工作目录</span><code>{thread.cwd || '未记录'}</code></div>
            <div className="codex-detail-meta"><span className="codex-detail-meta-label">JSONL</span><code>{thread.rollout_path || '未记录'}</code></div>
            <div className="codex-detail-meta"><span className="codex-detail-meta-label">最近更新</span><span>{formatDateTime(thread.updated_at)}</span></div>
            <div className="codex-detail-meta"><span className="codex-detail-meta-label">角色计数</span>
              <span>用户 {formatCount(data.user_message_count)} / 助手 {formatCount(data.assistant_message_count)}</span>
            </div>
          </div>
        </section>
        {selected && summary.length ? <MessageWorkspace detail={detail} colors={colors} threadIdentity={threadKey(selected)} />
          : <p className="codex-history-message-empty">当前会话还没有可显示的消息节点</p>}
      </div> : <p className="codex-history-message-empty">选择一条会话后查看消息内容</p>}
  </article>
}

function Tag({ children, tone = 'primary' }: { children: React.ReactNode; tone?: 'primary' | 'info' | 'warning' | 'success' }) {
  return <span className={`codex-history-detail-tag is-${tone}`}>{children}</span>
}

function MessageWorkspace({ detail, colors, threadIdentity }: {
  detail: ReturnType<typeof useHistoryDetail>
  colors: HistoryColors
  threadIdentity: string
}) {
  const { data, summary, current, processOpen, setProcessOpen } = detail
  const outline = useScrollTail('y')
  const content = useScrollTail('y')
  const { workspace, height, sizing, pointer } = useOutlineResize(data)
  const seq = current?.displayMessage.seq
  const textScroll = content.frame
  useLayoutEffect(() => { if (textScroll.current) textScroll.current.scrollTop = 0 }, [textScroll, threadIdentity, seq])
  if (!data || !current) return null

  const styleFor = (message: CodexThreadMessage) => colors.message(message, data.thread) as CSSProperties
  const card = (message: CodexThreadMessage, isProcess: boolean) => <MessageCard key={message.seq}
    message={message} image={detail.image(message)} style={styleFor(message)} isProcess={isProcess} />
  return <section ref={workspace} className="codex-message-workspace">
    <section className="codex-message-outline" style={{ height }}>
      <div className="codex-message-section-header"><span>节点摘要</span><small>点选卡片查看完整内容</small></div>
      <div ref={outline.frame} className="codex-message-outline-scroll">
        <div ref={outline.body} className="codex-message-outline-cards">
          {summary.map((item, index) => {
            const message = item.displayMessage
            const previous = summary[index - 1] ?? null
            return <button type="button" key={item.key}
              className={`codex-message-node-card is-${item.role}${message.seq === seq ? ' is-active' : ''}`}
              style={styleFor(message)} title={buildCompactMessageSummary(item, previous)} onClick={() => detail.select(message.seq)}>
              <span className="codex-message-node-inline">
                <strong className="codex-message-node-prefix">{buildCompactMessagePrefix(item, previous)}</strong>
                <span className="codex-message-node-inline-text">{summarizeMessageText(extractPreferredSummaryText(message.text), 4000)}</span>
              </span>
            </button>
          })}
        </div>
      </div>
    </section>

    <button type="button" className={`codex-message-resizer${sizing ? ' is-resizing' : ''}`}
      aria-label="拖拽调整节点摘要和完整内容高度" title="拖拽调整节点摘要和完整内容高度" {...pointer}>
      <span className="codex-message-resizer-indicator" />
    </button>

    <section className="codex-message-content">
      <div className="codex-message-section-header"><span>完整内容</span><small>{formatSelectedSummaryMeta(current)}</small></div>
      <div ref={content.frame} className="codex-message-scroll">
        <div ref={content.body} className="codex-message-list">
          {current.role === 'assistant' && current.processMessages.length > 0 && <details key={current.key}
            className="codex-message-process-details" open={processOpen} onToggle={event => setProcessOpen(event.currentTarget.open)}>
            <summary className="codex-message-process-summary">
              <span>过程 {formatCount(current.processMessages.length, ' 条')}</span><small>展开查看执行过程</small>
            </summary>
            <section className="codex-message-process-list">{current.processMessages.map(message => card(message, true))}</section>
          </details>}
          {card(current.displayMessage, false)}
        </div>
      </div>
    </section>
  </section>
}

function MessageCard({ message, image, style, isProcess }: {
  message: CodexThreadMessage
  image?: HistoryImageRead
  style: CSSProperties
  isProcess: boolean
}) {
  const blocks = buildMessageRenderBlocks(message, image && 'images' in image ? image.images : [])
  const placeholder = image && 'loading' in image ? '图片加载中' : image && 'error' in image ? image.error : '未读取到图片数据'
  return <article className={`codex-message-card ${isProcess ? 'codex-message-card-process' : `is-${message.role}`}`} style={style}>
    <div className="codex-message-header">
      <div className="codex-message-role">
        {/* Existing ChatDotRound graphic from Element Plus Icons (MIT). */}
        <svg aria-hidden="true" className="codex-message-icon" viewBox="0 0 1024 1024" fill="currentColor">
          <path d="m174.72 855.68 135.296-45.12 23.68 11.84C388.096 849.536 448.576 864 512 864c211.84 0 384-166.784 384-352S723.84 160 512 160 128 326.784 128 512c0 69.12 24.96 139.264 70.848 199.232l22.08 28.8-46.272 115.584zm-45.248 82.56A32 32 0 0 1 89.6 896l58.368-145.92C94.72 680.32 64 596.864 64 512 64 299.904 256 96 512 96s448 203.904 448 416-192 416-448 416a461.06 461.06 0 0 1-206.912-48.384l-175.616 58.56z" />
          <path d="M512 563.2a51.2 51.2 0 1 1 0-102.4 51.2 51.2 0 0 1 0 102.4m192 0a51.2 51.2 0 1 1 0-102.4 51.2 51.2 0 0 1 0 102.4m-384 0a51.2 51.2 0 1 1 0-102.4 51.2 51.2 0 0 1 0 102.4" />
        </svg>
        <strong>{formatMessageRole(message.role)}</strong>
        {message.phase && <Tag tone={message.phase === 'final_answer' ? 'success' : 'info'}>{formatMessagePhase(message.phase)}</Tag>}
      </div>
      <span className="codex-message-time">{formatDateTime(message.timestamp)}</span>
    </div>
    <section className="codex-message-body">{blocks.map(block => block.type === 'text'
      ? <pre key={block.key} className="codex-message-text">{block.text}</pre>
      : block.type === 'image' ? <figure key={block.key} className="codex-message-image-shell">
        <img className="codex-message-image" src={block.image?.image_url} alt={formatMessageImageAlt(message, block.imageIndex)} loading="lazy" />
      </figure> : <div key={block.key} className="codex-message-image-shell is-placeholder">
        <span className="codex-message-image-placeholder">{placeholder}</span>
      </div>)}</section>
  </article>
}

const outlineKey = 'codeyun:cluster:codex:message-outline-height:v1'

function outlineBounds(height?: number) {
  const available = Math.max(360, height ?? window.innerHeight - 430)
  const min = Math.min(220, Math.max(140, Math.floor((available - 12) * .3)))
  const max = Math.max(min, available - 12 - min)
  return { min, max, adaptive: Math.min(max, Math.max(min, Math.floor((available - 12) / 2))) }
}

function useOutlineResize(data: ReturnType<typeof useHistoryDetail>['data']) {
  const workspace = useRef<HTMLElement>(null)
  const [stored] = useState(() => {
    try {
      const value = localStorage.getItem(outlineKey)
      return value && Number.isFinite(Number(value)) ? Number(value) : null
    } catch { return null }
  })
  const manual = useRef(stored)
  const clamp = (value: number) => {
    const { min, max } = outlineBounds(workspace.current?.clientHeight)
    return Math.max(min, Math.min(max, Math.round(value)))
  }
  const [height, setHeight] = useState(() => clamp(stored ?? outlineBounds().adaptive))
  const [sizing, setSizing] = useState(false)
  const drag = useRef<{ id: number; y: number; start: number } | null>(null)
  useLayoutEffect(() => {
    const target = workspace.current
    if (!target) return
    const measure = () => {
      if (drag.current) return
      const bounds = outlineBounds(target.clientHeight)
      setHeight(Math.max(bounds.min, Math.min(bounds.max, manual.current ?? bounds.adaptive)))
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [data])

  function finish(event: PointerEvent<HTMLButtonElement>) {
    if (drag.current?.id !== event.pointerId) return
    if (event.type === 'pointerup') manual.current = clamp(drag.current.start + event.clientY - drag.current.y)
    drag.current = null
    setSizing(false)
    if (manual.current !== null) {
      setHeight(manual.current)
      try { localStorage.setItem(outlineKey, String(manual.current)) } catch { /* Layout is still usable. */ }
    }
  }

  return { workspace, height, sizing, pointer: {
    onPointerDown(event: PointerEvent<HTMLButtonElement>) {
      if (event.button !== 0) return
      event.preventDefault()
      drag.current = { id: event.pointerId, y: event.clientY, start: height }
      event.currentTarget.setPointerCapture(event.pointerId)
      setSizing(true)
    },
    onPointerMove(event: PointerEvent<HTMLButtonElement>) {
      if (drag.current?.id !== event.pointerId) return
      manual.current = clamp(drag.current.start + event.clientY - drag.current.y)
      setHeight(manual.current)
    },
    onPointerUp: finish, onPointerCancel: finish, onLostPointerCapture: finish,
  } }
}
