import React, { useCallback, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from 'react'
import { CalendarCards, type CalendarCardEntry, type OpenCalendarNote } from './CalendarNoteCard'
import './calendarSummaryGrid.css'

interface SummaryBucket {
  key: string
  cards: CalendarCardEntry[]
  hiddenCount: number
  loadingMore: boolean
}

interface SummaryMonth extends SummaryBucket {
  month: number
  label: string
}

interface SummaryYearMonth extends SummaryMonth {
  memoKey: string
  memo: string
  current: boolean
  sparse: boolean
  workload?: string
  generating: boolean
}

interface SummaryYear {
  year: number
  label: string
  period: string
  title: string
}

interface YearGrid {
  scale: 'year'
  year: number
  title: string
  generatingTitle: boolean
  displayedCount: number
  totalCount: number
  months: SummaryYearMonth[]
  monthLabelWidth: number
  onSetMonthLabelWidth: (width: number) => void
  onOpenMonth: (month: number) => void
  onSaveYearTitle: (draft: string) => void
  onSaveMonthMemo: (key: string, draft: string) => void
  onRegenerateYearTitle: () => void
  onRegenerateMonthTitle: (key: string) => void
}

interface VolumeGrid {
  scale: 'volume'
  id: string
  label: string
  dateRange: string
  years: (SummaryYear & { fullTitle: string; current: boolean; months: SummaryMonth[] })[]
  onOpenYear: (year: number) => void
  onOpenMonth: (year: number, month: number) => void
  onSaveYearTitle: (year: number, draft: string) => void
}

interface EraGrid {
  scale: 'era'
  dateRange: string
  volumes: { id: string; label: string; labelSegments: string[]; years: (SummaryYear & SummaryBucket)[] }[]
  onOpenVolume: (volume: string) => void
  onOpenYear: (year: number) => void
}

interface BucketActions {
  onOpenNote: OpenCalendarNote
  onLoadMore: (key: string) => void
}

export type CalendarSummaryGridProps = BucketActions & (YearGrid | VolumeGrid | EraGrid)

function EditableSummaryText({ text, draftText = text, kind, onSave }: {
  text: string
  draftText?: string
  kind: 'year-title' | 'volume-year-title' | 'year-month-memo'
  onSave: (draft: string) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const open = useRef(false)
  const isMemo = kind === 'year-month-memo'
  const placeholder = isMemo ? '阅读日记、总结' : '年标题'
  const focusEditor = useCallback((editor: HTMLInputElement | HTMLTextAreaElement | null) => {
    if (!editor) return
    editor.focus()
    editor.select()
  }, [])

  const finish = (save: boolean, value: string) => {
    if (!open.current) return
    open.current = false
    setDraft(null)
    if (save) onSave(value)
  }
  const handleKey = (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (event.nativeEvent.isComposing) return
    const save = event.key === 'Enter' && (!isMemo || event.ctrlKey)
    if (!save && event.key !== 'Escape') return
    event.preventDefault()
    event.stopPropagation()
    finish(save, event.currentTarget.value)
  }

  if (draft !== null) {
    const props = {
      'aria-label': placeholder,
      placeholder,
      className: `${kind}-input`,
      ref: focusEditor,
      defaultValue: draft,
      onClick: (event: React.MouseEvent) => event.stopPropagation(),
      onDoubleClick: (event: React.MouseEvent) => event.stopPropagation(),
      onKeyDown: handleKey,
      onBlur: (event: React.FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => finish(true, event.currentTarget.value),
    }
    return isMemo ? <textarea {...props} rows={3} /> : <input {...props} />
  }

  return <button type="button"
    className={`${isMemo ? kind : `${kind}-text`}${text ? '' : ' is-empty'}`}
    title={draftText || undefined}
    onClick={isMemo ? event => event.stopPropagation() : undefined}
    onDoubleClick={event => {
      event.stopPropagation()
      open.current = true
      setDraft(draftText)
    }}>
    <span className={text ? undefined : isMemo ? 'year-month-memo-placeholder' : 'year-title-placeholder'}>
      {text || (isMemo ? '写总结' : '写标题')}
    </span>
  </button>
}

function SummaryCards({ bucket, className, onOpenNote, onLoadMore }: BucketActions & {
  bucket: SummaryBucket
  className: string
}) {
  return <>
    <CalendarCards cards={bucket.cards} className={className} onOpen={onOpenNote} />
    {bucket.hiddenCount > 0 && <button type="button" className="year-more"
      title={`加载更多（剩余 ${bucket.hiddenCount} 条）`} disabled={bucket.loadingMore}
      onClick={() => onLoadMore(bucket.key)}>+{bucket.hiddenCount}</button>}
  </>
}

function SummaryHeading({ title, meta }: { title: string; meta: string }) {
  return <div className="year-summary">
    <div className="year-summary-title">{title}</div>
    <div className="year-summary-meta">{meta}</div>
  </div>
}

const DEFAULT_LABEL_WIDTH = 118
const MIN_LABEL_WIDTH = 80
const MAX_LABEL_WIDTH = 600
const clampLabelWidth = (width: number, max = MAX_LABEL_WIDTH) => Math.max(MIN_LABEL_WIDTH, Math.min(max, width))

function YearCalendar({ model }: { model: BucketActions & YearGrid }) {
  const [previewWidth, setPreviewWidth] = useState<number | null>(null)
  const table = useRef<HTMLDivElement>(null)
  const drag = useRef<{ pointer: number; x: number; initial: number; max: number; width: number } | null>(null)
  const labelWidth = previewWidth ?? model.monthLabelWidth

  function startResize(event: PointerEvent<HTMLDivElement>) {
    event.preventDefault()
    event.stopPropagation()
    const label = table.current?.querySelector('.year-month-label')
    if (event.button !== 0 || !table.current || !label || drag.current) return
    const initial = label.getBoundingClientRect().width
    drag.current = { pointer: event.pointerId, x: event.clientX, initial, max: Math.min(MAX_LABEL_WIDTH, table.current.clientWidth / 2), width: model.monthLabelWidth }
    setPreviewWidth(model.monthLabelWidth)
    event.currentTarget.setPointerCapture(event.pointerId)
  }
  function moveResize(event: PointerEvent<HTMLDivElement>) {
    const current = drag.current
    if (!current || current.pointer !== event.pointerId) return
    current.width = clampLabelWidth(current.initial + event.clientX - current.x, current.max)
    setPreviewWidth(current.width)
  }
  function finishResize(event: PointerEvent<HTMLDivElement>) {
    const current = drag.current
    if (!current || current.pointer !== event.pointerId) return
    drag.current = null
    model.onSetMonthLabelWidth(current.width)
    setPreviewWidth(null)
  }

  return <div className="year-container">
    <div className="year-summary">
      <div className="year-summary-heading">
        <span className="year-summary-title">{model.year}年</span>
        <EditableSummaryText kind="year-title" text={model.title} onSave={model.onSaveYearTitle} />
        <button type="button" className="year-title-regenerate" disabled={model.generatingTitle}
          title="根据月份标题生成年度标题，缺失月份自动补齐" aria-label="重新生成年度标题"
          onClick={event => { event.stopPropagation(); model.onRegenerateYearTitle() }}>{model.generatingTitle ? '生成中' : '↻'}</button>
      </div>
      <div className="year-summary-meta">{model.displayedCount}/{model.totalCount} 个节点</div>
    </div>
    <div ref={table} className={`year-month-table${previewWidth !== null ? ' is-resizing' : ''}`}
      style={{ '--month-label-width': `${labelWidth}px` } as CSSProperties}>
      <div className="month-label-resizer" role="separator" aria-label="调整月份标题列宽度" aria-orientation="vertical"
        tabIndex={0} aria-valuenow={Math.round(labelWidth)} aria-valuemin={MIN_LABEL_WIDTH} aria-valuemax={MAX_LABEL_WIDTH}
        title="拖拽调整列宽，双击恢复默认" onPointerDown={startResize} onPointerMove={moveResize}
        onPointerUp={finishResize} onPointerCancel={finishResize} onLostPointerCapture={finishResize}
        onDoubleClick={event => { event.stopPropagation(); model.onSetMonthLabelWidth(DEFAULT_LABEL_WIDTH) }}
        onKeyDown={event => {
          if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
          event.preventDefault()
          model.onSetMonthLabelWidth(clampLabelWidth(labelWidth + (event.key === 'ArrowLeft' ? -8 : 8)))
        }} />
      {model.months.map(month => <div key={month.month} className={`year-month-row${month.current ? ' is-current-month' : ''}`}>
        <div className="year-month-label">
          <div className="year-month-heading">
            <button type="button" className="year-month-name-button" title={`${month.label}，点击进入月视图`}
              onClick={() => model.onOpenMonth(month.month)}>{month.label}</button>
            {month.workload && <span className="lingnet-hours year-month-lingnet-hours">{month.workload}</span>}
            <button type="button" className="month-title-regenerate" disabled={month.generating}
              title="根据当月日记重新生成标题" aria-label={`重新生成${month.label}标题`}
              onClick={event => { event.stopPropagation(); model.onRegenerateMonthTitle(month.memoKey) }}>{month.generating ? '生成中' : '↻'}</button>
          </div>
          <EditableSummaryText kind="year-month-memo" text={month.memo} onSave={draft => model.onSaveMonthMemo(month.memoKey, draft)} />
        </div>
        <div className={`year-month-events${month.sparse ? ' is-sparse' : ''}`}>
          <SummaryCards bucket={month} className="year-event" onOpenNote={model.onOpenNote} onLoadMore={model.onLoadMore} />
        </div>
      </div>)}
    </div>
  </div>
}

function VolumeCalendar({ model }: { model: BucketActions & VolumeGrid }) {
  return <div className="volume-container">
    <SummaryHeading title={model.label} meta={model.dateRange} />
    <div className="volume-year-table">
      {model.years.map(year => <div key={year.year} className={`volume-year-row${year.current ? ' is-current-year' : ''}`}>
        <div className="volume-year-label">
          <button type="button" className="volume-year-name-button" title={`${year.period}，点击进入年视图`}
            onClick={() => model.onOpenYear(year.year)}>{year.label}</button>
          <EditableSummaryText kind="volume-year-title" text={year.title} draftText={year.fullTitle}
            onSave={draft => model.onSaveYearTitle(year.year, draft)} />
        </div>
        <div className="volume-year-months">
          {year.months.map(month => <div key={month.month} className="volume-month-group">
            <button type="button" className="volume-month-label" title={`${year.year}年${month.label}，点击进入月视图`}
              onClick={() => model.onOpenMonth(year.year, month.month)}>{month.label}</button>
            <div className="volume-month-events">
              <SummaryCards bucket={month} className="year-event volume-event" onOpenNote={model.onOpenNote} onLoadMore={model.onLoadMore} />
            </div>
          </div>)}
        </div>
      </div>)}
    </div>
  </div>
}

function EraCalendar({ model }: { model: BucketActions & EraGrid }) {
  return <div className="era-container">
    <SummaryHeading title="纪" meta={model.dateRange} />
    <div className="era-volume-table">
      {model.volumes.map(volume => <div key={volume.id} className="era-volume-row">
        <div className="era-volume-label">
          <button type="button" className="era-volume-name-button" title={`${volume.label}，点击进入卷视图`}
            onClick={() => model.onOpenVolume(volume.id)}>
            {volume.labelSegments.map(segment => <span key={segment} className="era-volume-name-segment">{segment}</span>)}
          </button>
        </div>
        <div className="era-year-list">
          {volume.years.map(year => <div key={year.year} className="era-year-item">
            <button type="button" className="era-year-button" title={`${year.period}，点击进入年视图`}
              onClick={() => model.onOpenYear(year.year)}>{year.label}</button>
            <div className="era-year-content">
              {year.title && <span className="era-year-title">{year.title}</span>}
              <SummaryCards bucket={year} className="year-event era-event" onOpenNote={model.onOpenNote} onLoadMore={model.onLoadMore} />
            </div>
          </div>)}
        </div>
      </div>)}
    </div>
  </div>
}

export function CalendarSummaryGrid(model: CalendarSummaryGridProps) {
  if (model.scale === 'year') return <YearCalendar key={model.year} model={model} />
  if (model.scale === 'volume') return <VolumeCalendar key={model.id} model={model} />
  return <EraCalendar model={model} />
}
