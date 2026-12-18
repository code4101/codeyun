import type { NoteProgramChannel } from '@/api/noteRepository'
import type { NoteProgramFields } from '@/features/notes/components/noteProgramEditor'
import type { CalendarMonthGridProps } from './CalendarMonthGrid'
import type { CalendarSummaryGridProps } from './CalendarSummaryGrid'
import type { CalendarToolbarProps } from './CalendarToolbar'

export type CalendarLayout = 'weighted' | 'uniform' | 'expanded'
export const calendarLayoutModes: { value: CalendarLayout; label: string; description: string }[] = [
  { value: 'weighted', label: '按内容分配', description: '内容多的周分配更多高度，日期格内独立滚动' },
  { value: 'uniform', label: '均匀网格', description: '每周等高，日期格内独立滚动' },
  { value: 'expanded', label: '完整展开', description: '显示全部条目，仅整个日历滚动' },
]

export interface CalendarWorkspaceModel {
  toolbar: CalendarToolbarProps
  grid: { month: Omit<CalendarMonthGridProps, 'onContext'> } | { summary: CalendarSummaryGridProps }
  loading: boolean
  layout: CalendarLayout
  compact: boolean
  active: boolean
  filters?: {
    target?: HTMLElement | null
    fields: NoteProgramFields
    draft: NoteProgramChannel
    view: NoteProgramChannel
    help?: string
    setDraft: (value: NoteProgramChannel) => void
    setView: (value: NoteProgramChannel) => void
    applyDraft: () => void
    resetDraft: () => void
    resetView: () => void
  }
  dayActions: {
    allowCreate: boolean
    importing: boolean
    setLayout: (value: CalendarLayout) => void
    setCompact: (value: boolean) => void
    create: (date: Date, format: 'html' | 'plate') => void
    importDiary: (date: Date) => void
  }
  setDaySize: (width: number, weekHeights: number[]) => void
}
