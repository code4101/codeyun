import React, { useEffect, useRef } from 'react'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { CalendarCards, type CalendarCardEntry, type OpenCalendarNote } from './CalendarNoteCard'
import './calendarMonthGrid.css'

export interface CalendarDayCell {
  key: string
  date: Date
  dayNum: number
  isCurrentMonth: boolean
  isToday: boolean
  isRest?: boolean | null
  holidayName?: string
  festival?: string
  jieQi?: string
  lunarDay: string
  workload?: string
  compactExpanded: boolean
  compactHeight?: number
  compactMoreTop?: number
  hiddenCount: number
  cards: CalendarCardEntry[]
}

export interface CalendarMonthGridProps {
  weekdays: string[]
  days: CalendarDayCell[]
  gridTemplateRows: string
  allowCreate: boolean
  onOpenNote: OpenCalendarNote
  onCreateNote: (date: Date) => void
  onContext: (event: MouseEvent, date?: Date) => void
  onCompactExpand: (day: string, expanded: boolean) => void
}

export function CalendarMonthGrid({ weekdays, days, gridTemplateRows, allowCreate, onOpenNote,
  onCreateNote, onContext, onCompactExpand }: CalendarMonthGridProps) {
  const surface = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (surface.current) return registerContextMenuSurface(surface.current)
  }, [])

  return <div ref={surface} className="calendar-container calendar-month-grid" onContextMenu={event => {
    event.preventDefault(); event.stopPropagation(); onContext(event.nativeEvent)
  }}>
    <div className="weekday-header">
      {weekdays.map(day => <div key={day} className="weekday-cell">{day}</div>)}
    </div>
    <div className="days-grid" style={{ gridTemplateRows }}>
      {days.map(day => <div key={day.key} className={`day-cell${day.isCurrentMonth ? '' : ' is-outside'}`}
        onContextMenu={event => {
          event.preventDefault(); event.stopPropagation(); onContext(event.nativeEvent, day.date)
        }}>
        <div className={day.isToday ? 'day-number is-today' : 'day-number'}>
          <div className="day-left">
            <span className={day.isRest ? 'solar-day is-rest-text' : 'solar-day'}>{day.dayNum}</span>
            {day.workload && <span className="lingnet-hours">{day.workload}</span>}
            {day.isToday && <span className="today-tag">今天</span>}
            {day.compactExpanded && <button type="button" className="compact-day-collapse"
              onClick={event => { event.stopPropagation(); onCompactExpand(day.key, false) }}>收起</button>}
            {day.holidayName && <span className={`holiday-marker${day.isRest === true ? ' is-rest' : day.isRest === false ? ' is-work' : ''}`}>
              {day.isRest === true ? '休' : '班'}
            </span>}
            {allowCreate && <button className="create-note-btn" type="button" title="添加笔记" aria-label="添加笔记"
              onClick={event => { event.stopPropagation(); onCreateNote(day.date) }}>+</button>}
          </div>
          <div className="day-right">
            <span className={day.festival || day.jieQi ? 'lunar-info is-festival' : 'lunar-info'}>
              {day.festival || day.jieQi || day.lunarDay}
            </span>
          </div>
        </div>
        <div className="day-content" style={{ height: day.compactHeight }}>
          <CalendarCards cards={day.cards} className="note-item" onOpen={onOpenNote} />
          {day.hiddenCount > 0 && <button type="button" className="compact-day-more" style={{ top: day.compactMoreTop }}
            aria-label={`展开当天剩余 ${day.hiddenCount} 条节点`}
            onClick={event => { event.stopPropagation(); onCompactExpand(day.key, true) }}>+{day.hiddenCount}</button>}
        </div>
      </div>)}
    </div>
  </div>
}
