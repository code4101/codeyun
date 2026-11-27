import React, { useEffect, useId, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { questionSize, type ImageSize } from '@lingnet/chat/questionSize'
import type { priceDetails } from '@lingnet/chat/tokenUsage'
import { formatChineseCompactNumber as number } from '@lingnet/numberFormat'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'
import './lingnetMessageMetrics.css'

export type MessageMetrics =
  | { kind: 'price'; label: string; detail: ReturnType<typeof priceDetails> }
  | { kind: 'question'; text: string; images: (ImageSize | undefined)[]; files: number }

export default function LingnetMessageMetrics({ metrics, active }: { metrics: MessageMetrics; active: boolean }) {
  if (metrics.kind === 'price') {
    const { label, detail } = metrics
    return <MetricTooltip className="price-trigger" label={label} name="查看本轮费用明细" active={active}>
      <div className="price-detail" style={{ '--amount-unit-width': detail.hasAmountUnit ? '1em' : '0px' } as CSSProperties}>
        <table aria-label="本轮费用明细">
          <thead><tr><th>维度</th><th>用量（tokens）</th><th>金额（¥）</th></tr></thead>
          <tbody>{detail.rows.map(row => <tr key={row.kind} aria-level={row.depth + 1}
            className={row.aggregate ? 'aggregate' : row.kind === 'estimated_total' ? 'total' : undefined}>
            <td>{row.branch && <span className="tree-branch" aria-hidden="true">{row.branch}</span>}{row.label}</td>
            <td>{row.usage}</td>
            <td>{row.amountParts ? <span className="amount-value">
              <span>{row.amountParts.integer}</span><span>{row.amountParts.fraction}</span><span>{row.amountParts.unit}</span>
            </span> : row.amount}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </MetricTooltip>
  }
  const { text, images, files } = metrics
  const detail = questionSize(text, images)
  const label = `${detail.total === undefined ? `文字 ${number(detail.textTokens)}` : number(detail.total)} tokens`
  if (!images.length && !files) return <span className="question-size">{label}</span>
  return <MetricTooltip className="question-size" label={label} name="查看本条提问的 token 估算" active={active}>
    <div className="question-size-detail">
      <table><tbody>
        <tr><td>文字</td><td>{number(detail.textTokens)}</td><td /></tr>
        {detail.imageTokens.map((tokens, index) => {
          const size = images[index]
          return <tr key={index}><td>图片 {index + 1}</td>
            <td>{tokens === undefined ? size ? '暂无法估算' : '尺寸待加载' : number(tokens)}</td>
            <td className="dimensions">{size && `${size.width} × ${size.height} px`}</td>
          </tr>
        })}
      </tbody></table>
    </div>
  </MetricTooltip>
}

function MetricTooltip({ className, label, name, active, children }: {
  className: string; label: string; name: string; active: boolean; children: React.ReactNode
}) {
  const [opened, setOpened] = useState(false)
  const anchor = useRef<HTMLSpanElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const touch = useRef(false)
  const id = useId()
  const visible = active && opened
  useConversationPopover(visible, anchor, popup, 'top', arrow)

  function close() {
    clearTimeout(timer.current)
    setOpened(false)
  }
  function show() {
    clearTimeout(timer.current)
    if (active) timer.current = window.setTimeout(() => setOpened(true), 200)
  }
  function leave() {
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setOpened(false), 100)
  }
  useEffect(() => {
    if (!active) close()
    return () => clearTimeout(timer.current)
  }, [active])
  useEffect(() => {
    if (!visible) return
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !anchor.current?.contains(event.target) && !popup.current?.contains(event.target)) close()
    }
    document.addEventListener('keydown', escape)
    document.addEventListener('pointerdown', outside)
    return () => {
      document.removeEventListener('keydown', escape)
      document.removeEventListener('pointerdown', outside)
    }
  }, [visible])

  return <>
    <span ref={anchor} className={className} tabIndex={active ? 0 : undefined} aria-label={name}
      aria-describedby={visible ? id : undefined}
      onPointerEnter={event => { if (event.pointerType !== 'touch') show() }}
      onPointerLeave={event => { if (event.pointerType !== 'touch') leave() }}
      onFocus={() => { if (!touch.current) show() }} onBlur={close}
      onPointerDown={event => { touch.current = event.pointerType === 'touch' }}
      onClick={() => { if (active && touch.current) { clearTimeout(timer.current); setOpened(value => !value) } }}
      onKeyDown={event => { if (event.key === 'Escape') close() }}>{label}</span>
    {visible && createPortal(<div ref={popup} id={id} className="lingnet-metric-tooltip" role="tooltip"
      onPointerEnter={() => clearTimeout(timer.current)} onPointerLeave={leave}>
      {children}<span ref={arrow} className="metric-arrow" aria-hidden="true" />
    </div>, conversationPopoverTarget(anchor.current))}
  </>
}
