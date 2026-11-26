import React, { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { useScrollTail } from '@/components/useScrollTail'
import type { WorkloadBounds, WorkloadDateRange } from './historyWorkloadModel'

const weekdays = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const monthName = new Intl.DateTimeFormat('en-US', { month: 'long' })
const dateKey = (date: Date | number) => {
  const d = new Date(date)
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-')
}
const monthOf = (value: Date | number, change = 0) => {
  const d = new Date(value)
  return new Date(d.getFullYear(), d.getMonth() + change, 1).getTime()
}
const dayOf = (month: number, day: number) => {
  const d = new Date(month)
  return new Date(d.getFullYear(), d.getMonth(), day).getTime()
}

function readDay(text: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return null
  const date = new Date(`${text}T00:00:00`)
  return Number.isFinite(date.getTime()) && dateKey(date) === text ? date : null
}

export function WorkloadDateRangePicker({ bounds, value, onChange }: {
  bounds: WorkloadBounds | null
  value: WorkloadDateRange
  onChange(range: WorkloadDateRange): void
}) {
  const root = useRef<HTMLDivElement>(null)
  const inputs = useRef<(HTMLInputElement | null)[]>([])
  const popup = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [months, setMonths] = useState<[number, number]>([0, 0])
  const [start, setStart] = useState<number | null>(null)
  const [hover, setHover] = useState<number | null>(null)
  const [text, setText] = useState<{ index: number; value: string } | null>(null)
  const visible = open && Boolean(bounds)

  function show() {
    if (!bounds || open) return
    const first = monthOf(value?.[0] ?? bounds.endMs)
    const last = monthOf(value?.[1] ?? bounds.endMs)
    setMonths([first, last > first ? last : monthOf(first, 1)])
    setStart(null)
    setHover(null)
    setOpen(true)
  }

  useLayoutEffect(() => {
    if (!visible) return
    const position = () => {
      const anchor = root.current?.getBoundingClientRect()
      const panel = popup.current
      if (!anchor || !panel) return
      const gap = 8
      const width = Math.min(646, window.innerWidth - 8)
      const below = window.innerHeight - anchor.bottom - 2 * gap
      const above = anchor.top - 2 * gap
      const belowAnchor = below >= 330 || below >= above
      const left = Math.max(4, Math.min(anchor.left, innerWidth - width - 4))
      panel.style.width = `${width}px`
      panel.style.left = `${left}px`
      panel.style.maxHeight = `${Math.max(100, belowAnchor ? below : above)}px`
      panel.style.top = belowAnchor ? `${Math.max(gap, anchor.bottom + gap)}px` : ''
      panel.style.bottom = belowAnchor ? '' : `${Math.max(gap, innerHeight - anchor.top + gap)}px`
    }
    const outside = (event: PointerEvent) => {
      const target = event.target as Node
      if (!root.current?.contains(target) && !popup.current?.contains(target)) setOpen(false)
    }
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape') return
      if (popup.current?.contains(document.activeElement)) inputs.current[0]?.focus()
      setText(null)
      setOpen(false)
    }
    position()
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [visible])

  function commitText() {
    if (!text || !bounds) return
    setText(null)
    const parsed = readDay(text.value)
    if (!parsed) return
    const next = new Date(Math.max(bounds.startMs, Math.min(bounds.endMs, parsed.getTime())))
    const other = value?.[1 - text.index] ?? next
    onChange(text.index === 0 ? [next, next > other ? next : other] : [next < other ? next : other, next])
  }

  function choose(day: number) {
    if (start === null) { setStart(day); setHover(day); return }
    onChange([new Date(Math.min(start, day)), new Date(Math.max(start, day))])
    setOpen(false)
    inputs.current[0]?.focus()
  }

  function navigate(index: number, delta: number) {
    setMonths(old => {
      const next = monthOf(old[index]!, delta)
      return index === 0 ? [Math.min(next, monthOf(old[1], -1)), old[1]] : [old[0], Math.max(next, monthOf(old[0], 1))]
    })
  }

  function inputKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Enter') {
      event.preventDefault()
      commitText()
      setOpen(false)
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      show()
      requestAnimationFrame(() => popup.current?.querySelector<HTMLButtonElement>('button[data-day]:not([disabled])')?.focus())
    }
  }

  const first = start ?? value?.[0].getTime()
  const last = start === null ? value?.[1].getTime() : hover ?? start
  return <div className="codex-workload-range-picker" ref={root} aria-disabled={!bounds}>
    <svg className="codex-workload-date-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" aria-hidden="true">
      <path d="M2.5 4.5h11v9h-11zM2.5 7h11M5 2.5v3M11 2.5v3M5 9h1m1.5 0h1M10 9h1M5 11h1m1.5 0h1" />
    </svg>
    {[0, 1].map(index => <React.Fragment key={index}>
      {index === 1 && <span className="codex-workload-date-separator">至</span>}
      <input ref={node => { inputs.current[index] = node }} disabled={!bounds}
        aria-label={index === 0 ? '开始日期' : '结束日期'} placeholder={index === 0 ? '开始日期' : '结束日期'}
        aria-haspopup="dialog" aria-expanded={visible} autoComplete="off"
        value={text?.index === index ? text.value : value?.[index] ? dateKey(value[index]!) : ''}
        onClick={show} onKeyDown={inputKey} onBlur={commitText} onChange={event => setText({ index, value: event.target.value })} />
    </React.Fragment>)}
    <button type="button" className="codex-workload-date-clear" aria-label="清空日期范围" title="清空日期范围"
      disabled={!value || !bounds} onClick={() => { setOpen(false); setText(null); onChange(null) }}>×</button>
    {visible && bounds && createPortal(<div ref={popup} role="dialog" aria-label="统计日期范围" className="codex-workload-date-popup">
      <CalendarScroll>{months.map((month, index) => <CalendarMonth key={index} month={month} bounds={bounds} first={first} last={last}
        previousDisabled={index === 1 && monthOf(month, -1) <= months[0]}
        nextDisabled={index === 0 && monthOf(month, 1) >= months[1]}
        navigate={delta => navigate(index, delta)} onChoose={choose} onHover={start === null ? undefined : setHover} />)}</CalendarScroll>
    </div>, document.body)}
  </div>
}

function CalendarScroll({ children }: { children: React.ReactNode }) {
  const scroll = useScrollTail('y')
  return <div ref={scroll.frame} className="codex-workload-date-scroll">
    <div ref={scroll.body} className="codex-workload-calendars">{children}</div>
  </div>
}

function moveCalendarFocus(event: KeyboardEvent<HTMLButtonElement>, day: number) {
  const offset = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key]
  if (offset === undefined) return
  const date = new Date(day)
  date.setDate(date.getDate() + offset)
  const next = event.currentTarget.closest('.codex-workload-date-popup')
    ?.querySelector<HTMLButtonElement>(`button[data-day="${date.getTime()}"]:not([disabled])`)
  event.preventDefault()
  next?.focus()
}

function CalendarMonth({ month, bounds, first, last, previousDisabled, nextDisabled, navigate, onChoose, onHover }: {
  month: number; bounds: WorkloadBounds; first?: number; last?: number; previousDisabled: boolean; nextDisabled: boolean
  navigate(delta: number): void; onChoose(day: number): void; onHover?(day: number): void
}) {
  const offset = new Date(month).getDay()
  const low = first === undefined || last === undefined ? undefined : Math.min(first, last)
  const high = first === undefined || last === undefined ? undefined : Math.max(first, last)
  return <div className="codex-workload-calendar">
    <div className="codex-workload-calendar-heading">
      <button type="button" aria-label="上一年" disabled={previousDisabled} onClick={() => navigate(-12)}>«</button>
      <button type="button" aria-label="上个月" disabled={previousDisabled} onClick={() => navigate(-1)}>‹</button>
      <strong>{new Date(month).getFullYear()}　{monthName.format(month)}</strong>
      <button type="button" aria-label="下个月" disabled={nextDisabled} onClick={() => navigate(1)}>›</button>
      <button type="button" aria-label="下一年" disabled={nextDisabled} onClick={() => navigate(12)}>»</button>
    </div>
    <div className="codex-workload-calendar-days">
      {weekdays.map(day => <span key={day}>{day}</span>)}
      {Array.from({ length: 42 }, (_, index) => {
        const day = dayOf(month, index + 1 - offset)
        const outside = monthOf(day) !== month
        const inRange = low !== undefined && high !== undefined && day >= low && day <= high
        return <button type="button" key={day} aria-label={dateKey(day)} data-day={day} data-outside={outside}
          data-range={inRange} data-edge={inRange && (day === low || day === high)}
          disabled={day < bounds.startMs || day > bounds.endMs || outside}
          onClick={() => onChoose(day)} onMouseEnter={() => onHover?.(day)} onFocus={() => onHover?.(day)}
          onKeyDown={event => moveCalendarFocus(event, day)}><span>{new Date(day).getDate()}</span></button>
      })}
    </div>
  </div>
}
