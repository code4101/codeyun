import React, { useId, useState } from 'react'
import { notesLines, type ChartNotes, type TooltipLine } from './quotaGraphs'

/** 窗口读数与悬浮说明的共享渲染；灵网详情可直接复用同一份行内布局。 */
export type QuotaWindow = { label?: string; remaining_percent: number; reset_at?: string }

export function tooltipLines(lines: TooltipLine[]) {
  return <>{lines.map((line, index) => <span key={index} className="codex-quota-tooltip-line"
    style={line.color ? { color: line.color } : undefined}>{line.text}</span>)}</>
}

export function QuotaHint({ text, label, className, dataLevel, children }: {
  text: React.ReactNode; label: string; className: string; dataLevel?: string; children: React.ReactNode
}) {
  const id = useId()
  const [visible, setVisible] = useState(false)
  return <span className="codex-quota-tooltip" onMouseLeave={() => setVisible(false)}>
    <button type="button" className={className} data-level={dataLevel} aria-label={label} aria-describedby={visible ? id : undefined}
      onMouseEnter={() => setVisible(true)} onFocus={() => setVisible(true)} onClick={() => setVisible(true)}
      onBlur={() => setVisible(false)} onKeyDown={event => { if (event.key === 'Escape') setVisible(false) }}>
      {children}
    </button>
    {visible && <span id={id} role="tooltip" className="codex-quota-tooltip-text">{text}</span>}
  </span>
}

export function formatStamp(value: string) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return value
  const pad = (input: number) => String(input).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export type HintRenderer = (props: {
  lines: TooltipLine[]; label: string; className: string; dataLevel?: string; children: React.ReactNode
}) => React.ReactNode

const defaultHint: HintRenderer = ({ lines, ...rest }) => <QuotaHint {...rest} text={tooltipLines(lines)} />

/** Match a reading's window label to its chart pace line so the external text
 *  carries the color legend without a separate explanation block. */
function windowTone(window: QuotaWindow, notes: ChartNotes) {
  const label = window.label?.trim()
  return label ? notes.paces.find(pace => pace.label.startsWith(label))?.color : undefined
}

export function Windows({ windows, stale = false, lastSuccess, notes, hint = defaultHint }: {
  windows: QuotaWindow[]; stale?: boolean; lastSuccess?: string; notes: ChartNotes; hint?: HintRenderer
}) {
  return <div className="codex-quota-values">
    {windows.map((window, index) => {
      const level = stale ? 'stale' : window.remaining_percent < 10 ? 'low' : window.remaining_percent < 30 ? 'warn' : undefined
      const valueLabel = [window.label, `${window.remaining_percent}%`].filter(Boolean).join(' ')
      const tone = windowTone(window, notes)
      return <React.Fragment key={window.label ?? index}>
        {hint({ lines: notesLines(notes, window.reset_at), label: valueLabel,
          className: 'codex-quota-value', dataLevel: level, children: <>
            {window.label && <span className="codex-quota-window" style={tone ? { color: tone } : undefined}>{window.label}</span>}
            {window.remaining_percent}%
          </> })}
      </React.Fragment>
    })}
    {stale && lastSuccess && <span className="codex-quota-value" data-level="stale">数据停在 {formatStamp(lastSuccess)}</span>}
  </div>
}
