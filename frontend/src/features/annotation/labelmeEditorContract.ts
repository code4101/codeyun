import type { LabelmeItem, LabelmeItemCache } from './labelmeBrowserModel'

export type AnnotationSourceMode = 'labelme' | 'ocr'

export interface LabelmeEditorState {
  entryId: string
  path: string
  item: LabelmeItem
  hasPreviousItem: boolean
  hasNextItem: boolean
  sourceMode: AnnotationSourceMode
}

export interface LabelmeEditorBinding {
  state: LabelmeEditorState
  signal: AbortSignal
  onBrowse: (offset: number) => void
  onCache: (item: LabelmeItem, value: LabelmeItemCache) => void
  onRename: (nextPath: string) => void
  onModeChange: (mode: AnnotationSourceMode) => void
}

export interface MountedLabelmeEditor {
  update: (state: LabelmeEditorState) => void
  confirmDiscard: (reason: string) => boolean
  unmount: () => void
}
