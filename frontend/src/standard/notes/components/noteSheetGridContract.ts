import type { NoteSheetAccessCapabilities, WorkbookRefItem } from '@/api/noteSheets'

export interface NoteSheetGridProps {
  sheetId: number
  workbookId?: number
  workbookTitle?: string
  accessCapabilities?: NoteSheetAccessCapabilities
  initialWorkspaceView?: 'sheet' | 'lookup' | null
  showSheetMenu?: boolean
}

export interface NoteSheetGridSync {
  id: number
  title: string
  version: number
  updatedAt: number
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
