import type { LibraryReaderTheme } from '@/features/reader/readerThemeOptions'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import type { ReaderWorkspaceController } from './createReaderWorkspace'
import type { ReaderDockTargets } from './ReaderDockLayout'
import type { readerLocation } from './bookReaderRoute'

export type ReaderLocation = { name: string; query?: ReturnType<typeof readerLocation>['query']; hash?: string }
export type ReaderDockMount = ReaderDockTargets & { fontSize?: number; onFontSize: (value: number) => void }

export interface ReaderSnapshot {
  tabs: ReturnType<ReaderWorkspaceController['getSnapshot']>['state']['tabs']
  active: string
  shelfOpen: boolean
  shelfActive: boolean
  settingsOpen: boolean
  settingsActive: boolean
  theme: LibraryReaderTheme
  windowItems: WorkspaceMenuItem[]
}

export interface ReaderContent {
  workspace: ReaderWorkspaceController
  resolve: (target: ReaderLocation) => string
  setTheme: (theme: LibraryReaderTheme) => void
  windowCommand: (id: string) => boolean
}

export function readerLocationHref({ name, query = {}, hash = '' }: ReaderLocation) {
  const normalized: BrowserQuery = { ...query }
  for (const key of Object.keys(normalized)) {
    if (normalized[key] === undefined) delete normalized[key]
  }
  return compatibilityHref({ path: name === 'PdfDocumentLibrary' ? '/notes/library' : '/reader', query: normalized, hash })
}
