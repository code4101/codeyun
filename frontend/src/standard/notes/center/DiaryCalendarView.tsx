import React from 'react'
import { CalendarView, type CalendarViewProps } from './CalendarView'
import type { CalendarSource } from './calendarControllerTypes'

const source: CalendarSource = {
  tabId: 'calendar',
  workbench: true,
  rules: [{
    action: 'exclude',
    matcher: { kind: 'field', field: 'custom_fields.wechat_daily_source', op: 'eq', value: 'mf:v4_db_storage' },
  }],
}

export type DiaryCalendarProps = Omit<CalendarViewProps, 'source' | 'label'>

export default function DiaryCalendarView(props: DiaryCalendarProps) {
  return <CalendarView {...props} source={source} />
}
