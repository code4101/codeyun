import React, { type ReactNode, useLayoutEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { WorkbookScroll } from '../sheets-manager/WorkbookDock'
import './sheetColumnPopovers.css'

export type ColumnFilterOptionStat = { value: string; label: string; count: number }
export type ColumnFilterOptionView = ColumnFilterOptionStat & { selected: boolean }
export type ColumnFilterOptionGroupChildView = ColumnFilterOptionView & { displayLabel: string }
export type ColumnFilterOptionGroupView = {
  key: string
  label: string
  count: number
  selected: boolean
  indeterminate: boolean
  expanded: boolean
  children: ColumnFilterOptionGroupChildView[]
}
export type ColumnFilterOptionListEntry =
  | { kind: 'group'; group: ColumnFilterOptionGroupView }
  | { kind: 'option'; option: ColumnFilterOptionView }

type Point = { x: number; y: number }
type DateShortcut = 'today' | 'this_month' | 'this_year'
type Options = {
  entries: readonly ColumnFilterOptionListEntry[]
  emptyText: string
  scopeText: string
  failed: boolean
  select: (value: string, selected: boolean) => void
  selectGroup: (group: ColumnFilterOptionGroupView, selected: boolean) => void
  toggleGroup: (key: string) => void
  all: () => void
  invert: () => void
  duplicates: () => void
  unique: () => void
}
type FilterRule =
  | { type: 'date'; start: string; end: string; change: (index: 0 | 1, value: string) => void; shortcut: (name: DateShortcut) => void }
  | { type: 'number'; operator: string; operators: readonly { value: string; label: string }[]; value: string; end: string;
      changeOperator: (value: string) => void; changeValue: (value: string) => void; changeEnd: (value: string) => void }
  | { type: 'text'; query: string; change: (value: string) => void }

export type SheetColumnPopoversProps = {
  filter: (Point & { column: number; title: string; rule: FilterRule; options?: Options; clear: () => void; apply: () => void; close: () => void }) | null
  note: (Point & { title: string; text: string }) | null
}

function Popover({ x, y, kind, title, children, close }: Point & {
  kind: 'filter' | 'note'; title: string; children: ReactNode; close?: () => void
}) {
  const root = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (kind === 'filter' && !root.current?.contains(document.activeElement)) {
      root.current?.focus({ preventScroll: true })
    }
  }, [kind])
  useLayoutEffect(() => {
    const element = root.current
    if (!element) return
    function place() {
      if (!element) return
      const rect = element.getBoundingClientRect()
      const margin = 12
      element.style.left = `${Math.max(margin, Math.min(x, window.innerWidth - rect.width - margin))}px`
      element.style.top = `${Math.max(margin, Math.min(y, window.innerHeight - rect.height - margin))}px`
    }
    place()
    const observer = new ResizeObserver(place)
    observer.observe(element)
    window.addEventListener('resize', place)
    return () => { observer.disconnect(); window.removeEventListener('resize', place) }
  }, [x, y])
  return <div ref={root} style={{ left: x, top: y }} tabIndex={kind === 'filter' ? -1 : undefined}
    className={`sheet-column-${kind}-popover`} role={kind === 'filter' ? 'dialog' : 'tooltip'}
    aria-label={kind === 'filter' ? `${title} 筛选条件` : title} onMouseDown={event => event.stopPropagation()}
    onKeyDown={event => {
      event.stopPropagation()
      if (event.key === 'Escape' && close) { event.preventDefault(); close() }
    }}>
    <div className="sheet-column-popover-title">{title}</div>
    {children}
  </div>
}

function FilterField({ value, change, label, type = 'text', decimal = false, placeholder, autoFocus = false }: {
  value: string; change: (value: string) => void; label: string; type?: 'date' | 'text';
  decimal?: boolean; placeholder?: string; autoFocus?: boolean
}) {
  const [draft, setDraft] = useState(value)
  useLayoutEffect(() => { setDraft(value) }, [value])
  return <input aria-label={label} type={type} inputMode={decimal ? 'decimal' : undefined}
    placeholder={placeholder} autoFocus={autoFocus} value={draft} onChange={event => {
      const text = event.currentTarget.value
      setDraft(text)
      change(text)
    }} />
}

function RuleFields({ rule }: { rule: FilterRule }) {
  if (rule.type === 'date') return <>
    <div className="sheet-column-filter-date-range">
      <FilterField label="开始日期" type="date" value={rule.start} change={value => rule.change(0, value)} />
      <span>至</span>
      <FilterField label="结束日期" type="date" value={rule.end} change={value => rule.change(1, value)} />
    </div>
    <div className="sheet-column-filter-tools">
      <button type="button" onClick={() => rule.shortcut('today')}>今天</button>
      <button type="button" onClick={() => rule.shortcut('this_month')}>本月</button>
      <button type="button" onClick={() => rule.shortcut('this_year')}>今年</button>
    </div>
  </>
  if (rule.type === 'number') return <div className="sheet-column-filter-number-rule">
    <select aria-label="比较运算" value={rule.operator} onChange={event => rule.changeOperator(event.currentTarget.value)}>
      {rule.operators.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>
    <FilterField label="数值" value={rule.value} change={rule.changeValue} placeholder="数值" decimal autoFocus />
    {rule.operator === 'between' && <>
      <span>至</span>
      <FilterField label="结束数值" value={rule.end} change={rule.changeEnd} placeholder="数值" decimal />
    </>}
  </div>
  return <FilterField label="包含关键字" value={rule.query} change={rule.change} placeholder="包含关键字" autoFocus />
}

function OptionRow({ label, displayLabel = label, count, selected, mixed, change }: {
  label: string; displayLabel?: string; count: number; selected: boolean; mixed?: boolean; change: (checked: boolean) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  useLayoutEffect(() => { if (input.current) input.current.indeterminate = !!mixed }, [mixed])
  return <label className="sheet-column-filter-option-row">
    <input ref={input} type="checkbox" checked={selected} onChange={event => change(event.currentTarget.checked)} />
    <span className="sheet-column-filter-option-label" title={label}>{displayLabel}</span>
    <span className="sheet-column-filter-option-count">({count})</span>
  </label>
}

function FilterOptions({ options }: { options: Options }) {
  return <>
    <div className="sheet-column-filter-tools">
      {options.scopeText && <span role="status" className={options.failed ? 'sheet-column-filter-error' : undefined}>{options.scopeText}</span>}
      <button type="button" onClick={options.all}>全选</button>
      <button type="button" onClick={options.invert}>反选</button>
      <button type="button" onClick={options.duplicates}>重复项</button>
      <button type="button" onClick={options.unique}>唯一项</button>
    </div>
    {options.entries.length ? <WorkbookScroll className="sheet-column-filter-option-list">
      {options.entries.map(entry => entry.kind === 'group' ? <div key={`group:${entry.group.key}`}>
        <div className="sheet-column-filter-group">
          <button type="button" aria-label={entry.group.expanded ? '收起分组' : '展开分组'} aria-expanded={entry.group.expanded}
            onClick={() => options.toggleGroup(entry.group.key)}>{entry.group.expanded ? '▾' : '▸'}</button>
          <OptionRow {...entry.group} mixed={entry.group.indeterminate} change={checked => options.selectGroup(entry.group, checked)} />
        </div>
        {entry.group.expanded && <div className="sheet-column-filter-children">
          {entry.group.children.map(option => <OptionRow key={option.value} {...option} change={checked => options.select(option.value, checked)} />)}
        </div>}
      </div> : <OptionRow key={`option:${entry.option.value}`} {...entry.option} change={checked => options.select(entry.option.value, checked)} />)}
    </WorkbookScroll> : <p className="sheet-column-filter-empty">{options.emptyText}</p>}
  </>
}

export function mountSheetColumnPopovers() {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  return {
    render({ filter, note }: SheetColumnPopoversProps) {
      root.render(<>
        {filter && <Popover key={filter.column} kind="filter" {...filter}>
          <form onSubmit={event => { event.preventDefault(); filter.apply() }}>
            <RuleFields rule={filter.rule} />
            {filter.options && <FilterOptions options={filter.options} />}
            <div className="sheet-column-filter-actions">
              <button type="button" onClick={filter.clear}>清除</button>
              <button type="submit">筛选</button>
            </div>
          </form>
        </Popover>}
        {note && <Popover kind="note" {...note}><div className="sheet-column-note-text">{note.text}</div></Popover>}
      </>)
    },
    dispose() { root.unmount(); host.remove() },
  }
}
