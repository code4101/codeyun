import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import { calendarWeightStyleViews, type CalendarScale } from './calendarWeightStyle'
import styles from './calendarToolbar.module.css'

export interface CalendarToolbarProps {
  workbench: boolean
  scale: CalendarScale
  year: number
  month: number
  volumeId: string
  volumes: readonly { id: string; label: string }[]
  help: string
  previousPeriodTitle: string
  nextPeriodTitle: string
  limit: { value: number; label: string; title: string }
  workload: { text: string; error: string; tone: 'warning' | 'info' }
  onScaleChange: (scale: CalendarScale) => void
  onPeriodChange: (year: number, month: number) => void
  onVolumeChange: (id: string) => void
  onPreviousPeriod: () => void
  onNextPeriod: () => void
  onPreviousYear: () => void
  onNextYear: () => void
  onToday: () => void
  onLimitChange: (limit: number) => void
  onRetryWorkload: () => void
}

export function CalendarToolbar(props: CalendarToolbarProps) {
  const { scale, year, month, workload } = props
  const scaleGroup = useId()

  return <div className={`${styles.panel} ${props.workbench ? styles.workbench : ''}`}>
    {!props.workbench && <div className={styles.heading}>
      <div className={styles.title}>后端筛选</div>
      <div className={styles.help}>{props.help}</div>
    </div>}
    <div className={styles.toolbar}>
      <div className={styles.controls}>
        <div className={styles.scales} role="radiogroup" aria-label="日历视图">
          {calendarWeightStyleViews.map(view => <label key={view.value}>
            <input type="radio" name={scaleGroup} checked={scale === view.value}
              onChange={() => props.onScaleChange(view.value)} />
            <span>{view.label}</span>
          </label>)}
        </div>
        {scale === 'month' && <CalendarMonthInput year={year} month={month} onChange={props.onPeriodChange} />}
        {scale === 'year' && <CalendarYearInput year={year} onChange={chosen => props.onPeriodChange(chosen, 1)} />}
        {scale === 'volume' && <select className={styles.volume} aria-label="选择分卷" value={props.volumeId}
          onChange={event => props.onVolumeChange(event.currentTarget.value)}>
          {props.volumes.map(volume => <option key={volume.id} value={volume.id}>{volume.label}</option>)}
        </select>}
        {scale !== 'era' && <div className={styles.nav}>
          {scale !== 'year' && <PeriodButton label="上一年" onClick={props.onPreviousYear}>«</PeriodButton>}
          <PeriodButton label={props.previousPeriodTitle} onClick={props.onPreviousPeriod}>‹</PeriodButton>
          <PeriodButton label={props.nextPeriodTitle} onClick={props.onNextPeriod}>›</PeriodButton>
          {scale !== 'year' && <PeriodButton label="下一年" onClick={props.onNextYear}>»</PeriodButton>}
        </div>}
        {scale === 'month'
          ? <button type="button" className={styles.button} onClick={props.onToday}>今天</button>
          : <VisibleLimit key={scale} {...props.limit} onChange={props.onLimitChange} />}
      </div>
      {(workload.text || workload.error) && <div className={styles.status}>
        {workload.text && <span role="status" data-tone={workload.tone} title={workload.error || undefined}>
          {workload.text}
        </span>}
        {workload.error && <button type="button" className={styles.retry} onClick={props.onRetryWorkload}>重试</button>}
      </div>}
    </div>
  </div>
}

function PeriodButton({ label, onClick, children }: { label: string; onClick: () => void; children: string }) {
  return <button type="button" className={`${styles.button} ${styles.periodButton}`} aria-label={label}
    title={label} onClick={onClick}>{children}</button>
}

function CalendarMonthInput({ year, month, onChange }: Pick<CalendarToolbarProps, 'year' | 'month'> & {
  onChange: CalendarToolbarProps['onPeriodChange']
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const value = `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}`

  function commit(text: string) {
    setDraft(null)
    const next = text.trim()
    const match = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(next)
    if (match && Number(match[1]) >= 100 && next !== value) onChange(Number(match[1]), Number(match[2]))
  }

  return <input type="month" lang="zh-CN" className={styles.dateInput} aria-label="选择月份"
    placeholder="YYYY-MM" value={draft ?? value} onChange={event => {
      const field = event.currentTarget
      // Unsupported month inputs remain editable as YYYY-MM.
      if (field.type === 'text') setDraft(field.value)
      else commit(field.value)
    }} onBlur={() => { if (draft !== null) commit(draft) }} onKeyDown={event => {
      if (draft === null || (event.key !== 'Enter' && event.key !== 'Escape')) return
      event.preventDefault()
      event.stopPropagation()
      if (event.key === 'Enter') commit(draft)
      else setDraft(null)
    }} />
}

function CalendarYearInput({ year, onChange }: { year: number; onChange: (value: number) => void }) {
  const yearsId = useId()
  const [draft, setDraft] = useState<string | null>(null)
  const firstSuggestedYear = Math.max(100, Math.floor(year / 10) * 10)

  function commit() {
    const text = draft?.trim() ?? ''
    setDraft(null)
    if (!/^\d{3,4}$/.test(text)) return
    const value = Number(text)
    if (value >= 100 && value !== year) onChange(value)
  }

  return <>
    <input type="text" inputMode="numeric" className={styles.dateInput} aria-label="选择年份"
      list={yearsId} value={draft ?? String(year)} onChange={event => setDraft(event.currentTarget.value)}
      onBlur={commit} onKeyDown={event => {
        if (event.key === 'Enter') {
          event.preventDefault()
          event.stopPropagation()
          commit()
        } else if (event.key === 'Escape' && draft !== null) {
          event.preventDefault()
          event.stopPropagation()
          setDraft(null)
        }
      }} />
    <datalist id={yearsId}>
      {Array.from({ length: 10 }, (_, offset) => firstSuggestedYear + offset).map(value =>
        <option key={value} value={String(value)} />)}
    </datalist>
  </>
}

function VisibleLimit({ value, label, title, onChange }: CalendarToolbarProps['limit'] & {
  onChange: (value: number) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const restoreFocus = useRef(false)
  const editing = draft !== null

  useLayoutEffect(() => {
    if (input.current) {
      input.current.focus()
      input.current.select()
    } else if (restoreFocus.current) {
      restoreFocus.current = false
      button.current?.focus()
    }
  }, [editing])

  function finish(commit: boolean) {
    setDraft(null)
    const text = draft?.trim() ?? ''
    // Apply the existing range and query rules only when the edit is committed.
    if (commit && /^\d+$/.test(text)) onChange(Number(text))
  }

  const edit = () => setDraft(String(value))

  return <div className={styles.limit} title={title}>
    <span>{label}</span>
    {draft === null ? <button ref={button} type="button" className={styles.limitValue}
      title="双击编辑显示条数" onDoubleClick={edit} onClick={event => { if (event.detail === 0) edit() }}>
      {value}
    </button> : <input ref={input} type="text" className={styles.limitInput} inputMode="numeric"
      aria-label="显示条数" value={draft} style={{ width: `${Math.max(1, draft.length)}ch` }}
      onChange={event => setDraft(event.currentTarget.value)} onBlur={() => finish(true)}
      onKeyDown={event => {
        if (event.key !== 'Enter' && event.key !== 'Escape') return
        event.preventDefault()
        event.stopPropagation()
        restoreFocus.current = true
        finish(event.key === 'Enter')
      }} />}
    <span>条</span>
  </div>
}
