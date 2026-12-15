import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useHoverIntent } from '@/components/overlay/useHoverIntent'
import { notesLines, windowPaceColor, type ChartNotes, type TooltipLine } from './quotaGraphs'
import { placeTooltip, type TooltipPosition } from './tooltipPlacement'

/** 窗口读数与悬浮说明的共享渲染；灵网详情可直接复用同一份行内布局。 */
export type QuotaWindow = { key?: string; label?: string; remaining_percent: number; reset_at?: string }

export function tooltipLines(lines: TooltipLine[]) {
  return <>{lines.map((line, index) => <span key={index} className="codex-quota-tooltip-line"
    style={line.color ? { color: line.color } : undefined}>{line.text}</span>)}</>
}

export function QuotaHint({ text, label, title, className, dataLevel, pressed, onActivate, children }: {
  text: React.ReactNode; label: string; title?: string; className: string; dataLevel?: string
  pressed?: boolean; onActivate?: () => void; children: React.ReactNode
}) {
  const id = useId()
  const { open: visible, openNow, closeNow, triggerHandlers, overlayHandlers }
    = useHoverIntent({ openDelay: 0, closeDelay: 220 })
  const [position, setPosition] = useState<TooltipPosition | null>(null)
  const trigger = useRef<HTMLSpanElement>(null)
  const tooltip = useRef<HTMLSpanElement>(null)

  useLayoutEffect(() => {
    if (!visible) {
      setPosition(current => current ? null : current)
      return
    }
    const triggerNode = trigger.current
    const tooltipNode = tooltip.current
    if (!triggerNode || !tooltipNode) return
    const update = () => {
      const anchor = triggerNode.getBoundingClientRect()
      const size = tooltipNode.getBoundingClientRect()
      setPosition(placeTooltip(anchor, { width: size.width, height: size.height },
        { width: window.innerWidth, height: window.innerHeight }))
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(tooltipNode)
    window.addEventListener('scroll', update, true)
    window.addEventListener('resize', update)
    return () => {
      observer.disconnect()
      window.removeEventListener('scroll', update, true)
      window.removeEventListener('resize', update)
    }
  }, [visible])

  useEffect(() => {
    if (!visible) return
    const closeOutside = (event: PointerEvent) => {
      const target = event.target as Node
      if (!trigger.current?.contains(target) && !tooltip.current?.contains(target)) closeNow()
    }
    document.addEventListener('pointerdown', closeOutside, true)
    return () => document.removeEventListener('pointerdown', closeOutside, true)
  }, [closeNow, visible])

  return <span ref={trigger} className="codex-quota-tooltip">
    <button type="button" className={className} title={title} data-level={dataLevel} aria-label={label} aria-describedby={visible ? id : undefined}
      aria-pressed={pressed} {...triggerHandlers} onFocus={openNow}
      onClick={() => { if (onActivate) { onActivate(); closeNow() } else openNow() }}
      onBlur={closeNow} onKeyDown={event => { if (event.key === 'Escape') closeNow() }}>
      {children}
    </button>
    {visible && createPortal(<span ref={tooltip} id={id} role="tooltip" className="codex-quota-tooltip-text"
      {...overlayHandlers}
      data-side={position?.side}
      style={{ left: position?.left ?? 0, top: position?.top ?? 0,
        visibility: position ? 'visible' : 'hidden',
        '--codex-quota-tooltip-arrow-left': `${position?.arrowLeft ?? 12}px` } as React.CSSProperties}>
      {text}
    </span>, document.body)}
  </span>
}

export function formatStamp(value: string) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return value
  const pad = (input: number) => String(input).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export type HintRenderer = (props: {
  lines: TooltipLine[]; label: string; title?: string; className: string; dataLevel?: string; children: React.ReactNode
  pressed?: boolean; onActivate?: () => void
}) => React.ReactNode

const defaultHint: HintRenderer = ({ lines, ...rest }) => <QuotaHint {...rest} text={tooltipLines(lines)} />

export function Windows({ windows, notes, hint = defaultHint,
  isPaceHidden, isPaceToggleable, onTogglePace,
  activeWindowKey, onSelectWindow }: {
  windows: QuotaWindow[]; notes: ChartNotes; hint?: HintRenderer
  isPaceHidden?(label: string): boolean; isPaceToggleable?(label: string): boolean
  onTogglePace?(label: string): void
  activeWindowKey?: string | null; onSelectWindow?(key: string): void
}) {
  return <div className="codex-quota-values">
    {windows.map((window, index) => {
      const level = window.remaining_percent < 10 ? 'low' : window.remaining_percent < 30 ? 'warn' : undefined
      const valueLabel = [window.label, `${window.remaining_percent}%`].filter(Boolean).join(' ')
      const windowLabel = window.label?.trim()
      const paceHidden = !!windowLabel && !!isPaceHidden?.(windowLabel)
      const selectableKey = window.key && onSelectWindow ? window.key : null
      const active = selectableKey !== null && selectableKey === activeWindowKey
      const activate = selectableKey !== null
        ? () => onSelectWindow?.(selectableKey)
        : windowLabel && onTogglePace && isPaceToggleable?.(windowLabel)
          ? () => onTogglePace(windowLabel)
          : undefined
      const tone = selectableKey !== null
        ? (active ? windowPaceColor(window.label, notes) : undefined)
        : (paceHidden ? undefined : windowPaceColor(window.label, notes))
      const windowClass = ['codex-quota-window', paceHidden ? 'is-pace-hidden' : '',
        active ? 'is-window-active' : ''].filter(Boolean).join(' ')
      return <React.Fragment key={selectableKey ?? windowLabel ?? index}>
        {hint({ lines: notesLines(notes, window.reset_at), label: valueLabel,
          ...(selectableKey !== null ? { title: `点击查看${window.label ?? ''}走势图` } : {}),
          className: 'codex-quota-value', dataLevel: level,
          ...(activate ? { pressed: selectableKey !== null ? active : !paceHidden, onActivate: activate } : {}), children: <>
            {window.label && <span className={windowClass}
              style={tone ? { color: tone } : undefined}>{window.label}</span>}
            {window.remaining_percent}%
          </> })}
      </React.Fragment>
    })}
  </div>
}
