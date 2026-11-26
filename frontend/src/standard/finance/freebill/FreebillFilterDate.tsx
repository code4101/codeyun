import React, { useEffect, useId, useRef, useState } from 'react'
import { FreebillFilterPopup } from './FreebillFilterPopup'
import { FreebillIcon } from './FreebillIcon'

const weekdays = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const monthNames = new Intl.DateTimeFormat('en', { month: 'long', timeZone: 'UTC' })
const pad = (value: number, width = 2) => String(value).padStart(width, '0')

function utcDay(year: number, month: number, day: number) {
  const date = new Date(0)
  date.setUTCFullYear(year, month, day)
  return date
}

function isoDay(date: Date) {
  return `${pad(date.getUTCFullYear(), 4)}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`
}

function parseDay(value: string) {
  const match = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(value.trim())
  if (!match) return null
  const [, year, month, day] = match.map(Number)
  const date = utcDay(year!, month! - 1, day!)
  return year && date.getUTCFullYear() === year && date.getUTCMonth() + 1 === month && date.getUTCDate() === day ? date : null
}

function monthOf(date: Date) {
  return utcDay(date.getUTCFullYear(), date.getUTCMonth(), 1)
}

function addMonths(date: Date, months: number) {
  return utcDay(date.getUTCFullYear(), date.getUTCMonth() + months, 1)
}

function today() {
  const now = new Date()
  return utcDay(now.getFullYear(), now.getMonth(), now.getDate())
}

function CalendarMonth({ month, position, id, first, last, choose, preview, navigate }: {
  month: Date
  position: 'single' | 'left' | 'right'
  id: string
  first: string
  last: string
  choose: (day: string) => void
  preview: (day: string) => void
  navigate: (months: number) => void
}) {
  const startDay = 1 - month.getUTCDay()
  const year = month.getUTCFullYear()
  const monthIndex = month.getUTCMonth()
  return <div className={`freebill-filter-month is-${position}`}>
    <div className="freebill-filter-month-title">
      <button type="button" className="is-prev" aria-label="上一年" onClick={() => navigate(-12)}>«</button>
      <button type="button" className="is-prev" aria-label="上个月" onClick={() => navigate(-1)}>‹</button>
      <strong>{year}　{monthNames.format(month)}</strong>
      <button type="button" className="is-next" aria-label="下个月" onClick={() => navigate(1)}>›</button>
      <button type="button" className="is-next" aria-label="下一年" onClick={() => navigate(12)}>»</button>
    </div>
    <div className="freebill-filter-day-grid">
      {weekdays.map(day => <span className="freebill-filter-weekday" key={day}>{day}</span>)}
      {Array.from({ length: 42 }, (_, index) => {
        const date = utcDay(year, monthIndex, startDay + index)
        const key = isoDay(date)
        if (date.getUTCMonth() !== monthIndex) return <span key={key} className="freebill-filter-outside-day">{date.getUTCDate()}</span>
        const endpoint = key === first || key === last
        const selected = Boolean(first && last && key >= first && key <= last)
        return <button key={key} id={`${id}-${key}`} type="button" data-day={key} aria-label={key} aria-pressed={endpoint}
          className={selected ? 'is-in-range' : undefined} onPointerEnter={() => preview(key)} onClick={() => choose(key)}>
          <span>{date.getUTCDate()}</span>
        </button>
      })}
    </div>
  </div>
}

export function FreebillFilterDate({ range, value, change }: {
  range: boolean
  value: readonly string[]
  change: (value: string[]) => void
}) {
  const [startValue = '', endValue = ''] = value
  const [draft, setDraft] = useState<[string, string]>([startValue, endValue])
  const [open, setOpen] = useState(false)
  const [month, setMonth] = useState(() => monthOf(parseDay(startValue) ?? today()))
  const [picked, setPicked] = useState('')
  const [hover, setHover] = useState('')
  const anchor = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const restoreFocus = useRef(false)
  const id = useId()

  useEffect(() => { setDraft([startValue, endValue]) }, [startValue, endValue])

  function show() {
    if (open) return
    setMonth(monthOf(parseDay(startValue) ?? today()))
    setPicked('')
    setHover('')
    setOpen(true)
  }

  function finish(next?: string[], focus = false) {
    restoreFocus.current = focus
    if (focus) input.current?.focus({ preventScroll: true })
    restoreFocus.current = false
    setOpen(false)
    if (next) {
      setDraft([next[0] ?? '', next[1] ?? ''])
      const current = range ? (startValue && endValue ? [startValue, endValue] : []) : (startValue ? [startValue] : [])
      if (JSON.stringify(next) !== JSON.stringify(current)) change(next)
    } else setDraft([startValue, endValue])
  }

  function choose(day: string) {
    if (!range) finish([day], true)
    else if (picked) finish([picked, day].sort(), true)
    else {
      setPicked(day)
      setHover('')
      setDraft([day, ''])
    }
  }

  function commitDraft() {
    if (picked) { finish(); return }
    const start = parseDay(draft[0])
    const end = parseDay(draft[1])
    if (!draft[0] && (!range || !draft[1])) {
      finish([])
    } else if (start && (!range || end)) {
      finish(end && range ? [isoDay(start), isoDay(end)].sort() : [isoDay(start)])
    } else finish()
  }

  function moveMonth(offset: number) {
    const next = addMonths(month, offset)
    if (next.getUTCFullYear() >= 1 && addMonths(next, range ? 1 : 0).getUTCFullYear() <= 9999) setMonth(next)
  }

  function focusDate(date: Date) {
    const key = isoDay(date)
    const button = document.getElementById(`${id}-${key}`)
    if (button?.getClientRects().length) button.focus({ preventScroll: true })
    else if (date.getUTCFullYear() >= 1 && addMonths(monthOf(date), range ? 1 : 0).getUTCFullYear() <= 9999) {
      setMonth(monthOf(date))
      window.requestAnimationFrame(() => document.getElementById(`${id}-${key}`)?.focus({ preventScroll: true }))
    }
  }

  const first = picked && hover ? [picked, hover].sort()[0]! : picked || startValue
  const last = picked && hover ? [picked, hover].sort()[1]! : picked ? '' : range ? endValue : startValue
  const labels = range ? ['开始日期', '结束日期'] : ['日期']
  return <div ref={anchor} className={`freebill-date-input ${range ? 'date-range' : 'date-single'}${open ? ' is-open' : ''}`}
    onClick={event => { if (event.target === event.currentTarget) show() }}
    onKeyDown={event => {
      if (open && event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        finish(undefined, true)
        return
      }
      const target = event.target as HTMLElement
      if (target instanceof HTMLInputElement) {
        if (event.key === 'Enter') {
          event.preventDefault()
          if (open) commitDraft()
          else show()
        } else if (event.key === 'ArrowDown') {
          event.preventDefault()
          if (!open) show()
          else focusDate(parseDay(draft[0]) ?? month)
        }
      } else {
        const day = target.dataset.day
        const offsets: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }
        const offset = offsets[event.key]
        const date = day && parseDay(day)
        if (!date || !offset) return
        event.preventDefault()
        date.setUTCDate(date.getUTCDate() + offset)
        focusDate(date)
      }
    }}>
    <button type="button" className="freebill-date-trigger" aria-label={range ? '打开日期范围日历' : '打开日历'}
      aria-expanded={open} onClick={() => open ? finish() : show()}><FreebillIcon icon="Calendar" /></button>
    {labels.map((label, index) => <React.Fragment key={label}>
      {index === 1 && <span className="freebill-date-separator" aria-hidden="true" onClick={show}>-</span>}
      <input ref={index === 0 ? input : undefined} type="text" autoComplete="off" aria-label={label}
        placeholder={label} value={draft[index]} aria-haspopup="dialog" aria-expanded={open}
        onFocus={() => { if (!restoreFocus.current) show() }} onClick={show}
        onChange={event => {
          const text = event.currentTarget.value
          setPicked('')
          setDraft(current => index === 0 ? [text, current[1]] : [current[0], text])
        }} />
    </React.Fragment>)}
    <button type="button" className="freebill-filter-clear" aria-label="清除日期" disabled={!startValue && !endValue}
      onMouseDown={event => event.preventDefault()} onClick={() => finish([], true)}><FreebillIcon icon="CircleClose" /></button>
    {open && <FreebillFilterPopup anchor={anchor} close={commitDraft} align="center"
      className={range ? 'freebill-date-popup is-range' : 'freebill-date-popup'}>
      <div role="dialog" aria-label={range ? '选择日期范围' : '选择日期'} className="freebill-filter-months">
        <CalendarMonth month={month} position={range ? 'left' : 'single'} id={id} first={first} last={last}
          choose={choose} preview={setHover} navigate={moveMonth} />
        {range && <CalendarMonth month={addMonths(month, 1)} position="right" id={id} first={first} last={last}
          choose={choose} preview={setHover} navigate={moveMonth} />}
      </div>
    </FreebillFilterPopup>}
  </div>
}
