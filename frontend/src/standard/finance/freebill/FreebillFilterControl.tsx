import React, { useEffect, useId, useRef, useState } from 'react'
import { useHoverIntent } from '@/components/overlay/useHoverIntent'
import { useScrollTail } from '@/components/useScrollTail'
import { FreebillFilterDate } from './FreebillFilterDate'
import { FreebillFilterPopup } from './FreebillFilterPopup'
import { FreebillIcon } from './FreebillIcon'
import './freebillFilterControls.css'

export interface FilterOption { value: string; label: string }

export type FilterControl =
  | { kind: 'select'; className: string; label: string; value: string; options: readonly FilterOption[]; searchable?: boolean; change: (value: string) => void }
  | { kind: 'date-range'; value: string[]; change: (value: string[]) => void }
  | { kind: 'date'; value: string; change: (value: string) => void }
  | { kind: 'number'; className?: string; label: string; value?: number; year?: boolean; change: (value?: number) => void }
  | { kind: 'text'; value: string; placeholder: string; change: (value: string) => void }
  | { kind: 'button'; className?: string; label: string; icon?: 'add' | 'remove'; appearance?: 'primary'; loading?: boolean; click: () => void }
  | { kind: 'help'; text: string }
  | { kind: 'order'; index: number; total: number; move: (from: number, to: number) => void }


function FilterSelect({ spec }: { spec: Extract<FilterControl, { kind: 'select' }> }) {
  const anchor = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(-1)
  const id = useId()
  const selected = spec.options.find(option => option.value === spec.value)
  const label = selected?.label ?? spec.value
  const visible = spec.searchable && query
    ? spec.options.filter(option => option.label.toLocaleLowerCase().includes(query.toLocaleLowerCase()))
    : spec.options
  const optionId = (index: number) => `${id}-option-${index}`

  useEffect(() => {
    if (open && active >= 0) document.getElementById(optionId(active))?.scrollIntoView({ block: 'nearest' })
  }, [id, open, active])

  function show() {
    setQuery('')
    setOpen(true)
    setActive(selected ? spec.options.indexOf(selected) : -1)
  }

  function close() {
    setOpen(false)
    setActive(-1)
  }

  function choose(value: string) {
    close()
    spec.change(value)
  }

  return <div className={`freebill-filter-select ${spec.className}${open ? ' is-open' : ''}`} ref={anchor}>
    <input ref={input} role="combobox" aria-label={spec.label} aria-expanded={open} aria-controls={open ? id : undefined}
      aria-activedescendant={open && active >= 0 && active < visible.length ? optionId(active) : undefined}
      aria-autocomplete={spec.searchable ? 'list' : 'none'} autoComplete="off" readOnly={!spec.searchable}
      value={open && spec.searchable ? query : label} placeholder={open && label ? label : 'Select'}
      onClick={() => { if (open && !spec.searchable) close(); else if (!open) show() }}
      onChange={event => {
        const text = event.currentTarget.value
        if (!open) show()
        setQuery(text)
        setActive(0)
      }}
      onKeyDown={event => {
        if (event.key === 'Escape' && open) {
          event.preventDefault()
          event.stopPropagation()
          close()
        } else if (event.key === 'Tab') close()
        else if (event.key === 'Enter') {
          event.preventDefault()
          if (!open) show()
          else if (visible[active]) choose(visible[active].value)
        } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault()
          if (!open) show()
          setActive(index => visible.length
            ? (index < 0 ? (event.key === 'ArrowDown' ? 0 : visible.length - 1)
              : (index + visible.length + (event.key === 'ArrowDown' ? 1 : -1)) % visible.length)
            : -1)
        }
      }} />
    {spec.searchable && spec.value && <button type="button" className="freebill-filter-clear" aria-label="清除规则值"
      onMouseDown={event => event.preventDefault()} onClick={() => { input.current?.focus(); choose('') }}>
      <FreebillIcon icon="CircleClose" />
    </button>}
    {open && <FreebillFilterPopup anchor={anchor} close={close} className="freebill-select-popup">
      <FilterOptions id={id} label={spec.label}>
          {visible.map((option, index) => <div key={option.value} id={optionId(index)} role="option"
            aria-selected={option.value === spec.value} className={index === active ? 'is-active' : undefined}
            onPointerEnter={() => setActive(index)} onMouseDown={event => event.preventDefault()} onClick={() => choose(option.value)}>
            {option.label}
          </div>)}
          {!visible.length && <div className="freebill-select-empty">{query ? 'No matching data' : 'No data'}</div>}
      </FilterOptions>
    </FreebillFilterPopup>}
  </div>
}

function FilterOptions({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  const scroll = useScrollTail('y')
  return <div ref={scroll.frame} className="freebill-select-scroll" role="listbox" aria-label={label} id={id}>
    <div ref={scroll.body}>{children}</div>
  </div>
}

function FilterNumber({ spec }: { spec: Extract<FilterControl, { kind: 'number' }> }) {
  const [text, setText] = useState<string | null>(null)
  const display = text ?? String(spec.value ?? '')

  function commit(next: string) {
    const number = next.trim() === '' ? NaN : Number(next)
    if (!Number.isFinite(number)) spec.change(undefined)
    else spec.change(spec.year ? Math.max(1, Math.min(9999, Math.round(number))) : number)
  }

  function step(delta: number) {
    const value = Number(display)
    const current = Number.isFinite(value) ? value : 0
    if (delta > 0 && current >= Number.MAX_SAFE_INTEGER || delta < 0 && current <= Number.MIN_SAFE_INTEGER) return
    // An integer step should preserve the existing fractional precision.
    const places = Math.min(15, String(current).split('.')[1]?.length ?? 0)
    commit((current + delta).toFixed(places))
    setText(null)
  }

  return <div className={`freebill-filter-number ${spec.className ?? ''}`}>
    <input type="text" inputMode={spec.year ? 'numeric' : 'decimal'} role="spinbutton" aria-label={spec.label}
      aria-valuemin={spec.year ? 1 : undefined} aria-valuemax={spec.year ? 9999 : undefined}
      aria-valuenow={spec.value} value={display}
      onChange={event => {
        const value = event.currentTarget.value
        setText(value)
        if (value === '' || Number.isFinite(Number(value))) commit(value)
      }} onBlur={() => setText(null)} onKeyDown={event => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        event.preventDefault()
        step(event.key === 'ArrowUp' ? 1 : -1)
      }} />
    <div className="freebill-filter-steppers">
      <button type="button" aria-label={`增加${spec.label}`} tabIndex={-1} disabled={spec.year && spec.value === 9999}
        onMouseDown={event => event.preventDefault()} onClick={() => step(1)} />
      <button type="button" aria-label={`减少${spec.label}`} tabIndex={-1} disabled={spec.year && spec.value === 1}
        onMouseDown={event => event.preventDefault()} onClick={() => step(-1)} />
    </div>
  </div>
}

function FilterText({ spec }: { spec: Extract<FilterControl, { kind: 'text' }> }) {
  const input = useRef<HTMLInputElement>(null)
  return <div className="freebill-filter-text text-input">
    <input ref={input} aria-label={spec.placeholder} placeholder={spec.placeholder} value={spec.value}
      onChange={event => spec.change(event.currentTarget.value)} />
    {spec.value && <button type="button" aria-label="清除关键字" className="freebill-filter-clear"
      onClick={() => { spec.change(''); input.current?.focus() }}><FreebillIcon icon="CircleClose" /></button>}
  </div>
}

function FilterHelp({ text }: { text: string }) {
  const id = useId()
  const tip = useRef<HTMLSpanElement>(null)
  const { open, openNow, closeNow, triggerHandlers, overlayHandlers }
    = useHoverIntent({ openDelay: 120, closeDelay: 220, overlayRef: tip })
  return <span className="freebill-filter-help" tabIndex={0} aria-describedby={open ? id : undefined}
    aria-label="筛选说明" data-open={open} {...triggerHandlers} onFocus={openNow} onBlur={closeNow}
    onClick={openNow} onKeyDown={event => { if (event.key === 'Escape') closeNow() }}>
    <FreebillIcon icon="QuestionFilled" /><span ref={tip} id={id} role="tooltip" {...overlayHandlers}>{text}</span>
  </span>
}

export function FreebillFilterControl({ spec }: { spec: FilterControl }) {
  switch (spec.kind) {
    case 'select': return <FilterSelect spec={spec} />
    case 'date-range': return <FreebillFilterDate range value={spec.value} change={spec.change} />
    case 'date': return <FreebillFilterDate range={false} value={[spec.value]} change={values => spec.change(values[0] ?? '')} />
    case 'number': return <FilterNumber spec={spec} />
    case 'text': return <FilterText spec={spec} />
    case 'button': {
      const icon = spec.icon === 'add' ? 'Plus' : spec.icon === 'remove' ? 'Delete' : null
      return <button type="button"
        className={['freebill-filter-button', spec.className, spec.appearance === 'primary' ? 'is-primary' : 'is-text', spec.icon === 'remove' ? 'is-danger' : null].filter(Boolean).join(' ')}
        onClick={spec.click} disabled={spec.loading} aria-busy={spec.loading || undefined}
        {...(icon ? { 'aria-label': spec.label, title: spec.label } : {})}>
        {spec.loading && <span className="freebill-toolbar-spinner" aria-hidden="true" />}
        {icon ? <FreebillIcon icon={icon} /> : spec.label}
      </button>
    }
    case 'help': return <FilterHelp text={spec.text} />
    case 'order': {
      const order = String(spec.index + 1).padStart(spec.total < 10 ? 1 : String(spec.total).length, '0')
      return <button type="button" className="sortable-order-handle" title={`拖拽调整顺序（当前第 ${order} 项）`}
        aria-label={`拖拽调整顺序，当前第 ${order} 项`} onKeyDown={event => {
          if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
          event.preventDefault()
          spec.move(spec.index, spec.index + (event.key === 'ArrowUp' ? -1 : 1))
        }}>{order}</button>
    }
  }
}
