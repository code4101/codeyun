import type { NoteProgramRule, NoteRepository } from '@/api/noteRepository'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import type { AccountSession } from '@/features/account/accountSession'
import type { RouteNavigation } from '@/router/reactRoute'
import type { CalendarWorkspaceModel } from './calendarWorkspaceModel'
import type { DiarySettings } from './diarySettings'
import type { NoteDetailsState } from './noteDetailsState'

export interface CalendarPresentation {
  active: boolean
  filterTarget?: HTMLElement | null
  settings?: DiarySettings
}
export interface CalendarSource {
  tabId: string
  workbench?: boolean
  allowCreate?: boolean
  showLingnetWorkload?: boolean
  rules: NoteProgramRule[]
}
export interface CalendarContext {
  account: AccountSession
  navigation: RouteNavigation
  currentPath: () => string
  repository: NoteRepository
  details: NoteDetailsState
  signal: AbortSignal
  notice: (notice: HtmlEditorNotice) => void
}
export interface CalendarPrompt {
  title: string
  message: string
  confirmText: string
  cancelText?: string
}
export interface CalendarControllerOptions {
  context: CalendarContext
  source: CalendarSource
  initial: CalendarPresentation
  publish: (model: CalendarWorkspaceModel) => void
  prompt: (prompt: CalendarPrompt) => Promise<boolean>
}
