import React, { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { formatChineseCompactNumber } from '@lingnet/numberFormat'
import { useConversationPopover } from './useConversationPopover'
import './lingnetComposerControls.css'

export default function LingnetContextMeter({ used, window: capacity }: { used: number; window: number }) {
  const id = useId()
  const anchor = useRef<HTMLSpanElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const timer = useRef<number>(undefined)
  const [open, setOpen] = useState(false)
  const percent = capacity > 0 ? Math.max(0, Math.min(100, used / capacity * 100)) : null
  const formatted = `${formatChineseCompactNumber(used)}/${percent === null
    ? '未知' : `${formatChineseCompactNumber(capacity)} （${Math.round(percent)}%）`}`

  useConversationPopover(open, anchor, surface, 'top', arrow)
  useEffect(() => () => window.clearTimeout(timer.current), [])

  function schedule(visible: boolean) {
    window.clearTimeout(timer.current)
    if (visible) timer.current = window.setTimeout(() => setOpen(true), 150)
    else setOpen(false)
  }

  return <>
    <span ref={anchor} className={`context-meter lingnet-context-meter${percent !== null && percent >= 80 ? ' tight' : ''}${percent !== null && percent >= 95 ? ' full' : ''}`}
      role="img" aria-label={`上下文窗口 ${formatted}`} aria-describedby={open ? id : undefined} tabIndex={0}
      onPointerEnter={event => { if (event.pointerType !== 'touch') schedule(true) }}
      onPointerLeave={() => schedule(false)} onFocus={() => schedule(true)} onBlur={() => schedule(false)}
      onKeyDown={event => {
        if (event.key === 'Escape' && open) { event.stopPropagation(); schedule(false) }
      }}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle className="track" cx="12" cy="12" r="8.5" />
        {percent !== null && <circle className="used" cx="12" cy="12" r="8.5" pathLength={100} strokeDasharray={`${percent} 100`} />}
      </svg>
    </span>
    {open && createPortal(<div id={id} ref={surface} className="lingnet-composer-popover lingnet-context-tip" role="tooltip">
      <div>上下文窗口</div><div>{formatted}</div>
      <span ref={arrow} className="lingnet-composer-arrow" aria-hidden="true" />
    </div>, document.body)}
  </>
}
