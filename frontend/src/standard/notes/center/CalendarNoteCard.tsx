import React, { type CSSProperties, type MouseEvent } from 'react'
import { NoteFormIcon, NoteProgressOutline } from '@/features/notes/components/NoteVisuals'
import type { NoteProgress } from '@/features/notes/noteProgress'
import type { getCalendarWeightVisual } from './calendarWeightStyle'
import './calendarNoteCard.css'

export interface CalendarCardEntry {
  id: string
  label: string
  day?: string
  form?: string | null
  tooltip?: string
  visual: ReturnType<typeof getCalendarWeightVisual>
  progress?: NoteProgress
  showProgress?: boolean
  maxLines?: number
  placement?: CSSProperties
}

export type OpenCalendarNote = (id: string, event: globalThis.MouseEvent) => void

export function CalendarNoteCard({ entry, className, onOpen }: {
  entry: CalendarCardEntry
  className: string
  onOpen: OpenCalendarNote
}) {
  const { id, label, day, form, tooltip, visual, progress, showProgress, maxLines, placement } = entry
  const style = {
    color: visual.color, '--note-fill': visual.backgroundColor, fontWeight: visual.fontWeight,
    height: visual.height, fontSize: visual.fontSize, '--note-progress-color': visual.progressColor,
    ...placement,
  } as CSSProperties
  function showClippedTitle(event: MouseEvent<HTMLButtonElement>) {
    if (tooltip) return
    const card = event.currentTarget
    const title = card.querySelector('.note-title-text')
    if (title && (title.scrollWidth > title.clientWidth || title.scrollHeight > title.clientHeight)) card.title = label
    else card.removeAttribute('title')
  }

  return <button type="button" className={`calendar-note-card ${className}`} style={style} title={tooltip}
    onMouseEnter={showClippedTitle} onClick={event => { event.stopPropagation(); onOpen(id, event.nativeEvent) }}>
    {day && <span className="calendar-note-day">{day}</span>}
    <NoteFormIcon form={form} className="calendar-note-form" />
    <span className={`note-title-text${maxLines === undefined ? '' : ' is-wrapped'}${progress?.discarded ? ' is-discarded' : ''}`}
      style={{ maxHeight: maxLines === undefined ? undefined : `${maxLines * 1.25}em` }}>{label}</span>
    {progress && showProgress !== false && <NoteProgressOutline progress={progress} />}
  </button>
}

export function CalendarCards({ cards, className, onOpen }: {
  cards: CalendarCardEntry[]
  className: string
  onOpen: OpenCalendarNote
}) {
  return <>{cards.map(entry => <CalendarNoteCard key={entry.id} entry={entry} className={className} onOpen={onOpen} />)}</>
}
