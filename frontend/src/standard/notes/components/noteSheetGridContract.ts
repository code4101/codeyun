import type { NoteSheetAccessCapabilities, NoteSheetDetail, WorkbookRefItem } from '@/api/noteSheets'

export interface NoteSheetNavigation {
  currentPath(): string
  push(path: string): void
}

export interface NoteSheetGridProps {
  sheetId: number
  workbookId?: number
  workbookTitle?: string
  accessCapabilities?: NoteSheetAccessCapabilities
  initialDetail?: NoteSheetDetail | null
  initialWorkspaceView?: 'sheet' | 'lookup' | null
  showSheetMenu?: boolean
  independentAttendance?: boolean
  showBackButton?: boolean
  showUserIdentity?: boolean
  backTo?: string
  backLabel?: string
}

export interface NoteSheetGridSync {
  id: number
  title: string
  version: number
  updatedAt: number
  parentWorkbookId?: number | null
  workbookItems: WorkbookRefItem[]
}

export interface NoteSheetGridError {
  sheetId: number
  status: number | null
  message: string
}

export interface NoteSheetGridEvents {
  onMissing: (id: number) => void
  onLoadError: (error: NoteSheetGridError) => void
  onSheetSync: (sheet: NoteSheetGridSync) => void
}

export interface NoteSheetGridHandle {
  flush(): Promise<void>
  rename(title: string): Promise<void>
  configure(): void
  definedNames(): void
  hideEmptyColumns(): void
  detectOptionFilters(): void
}
