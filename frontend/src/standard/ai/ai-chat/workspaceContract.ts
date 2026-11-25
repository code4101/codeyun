import type { ChatModelOption } from './ModelPool'

export type AiChatViewMode = 'chat' | 'battle'

export function formatChatFileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

export interface ChatComposerState {
  draft: string
  ready: boolean
  images: readonly { id: string; name: string; preview_url: string; size: number }[]
  canAttach: boolean
  canSend: boolean
  sending: boolean
  note: string
  capability: string
}

export interface ChatWorkspaceSnapshot {
  mode: AiChatViewMode
  error: string
  configured: boolean
  selected: readonly ChatModelOption[]
  available: readonly ChatModelOption[]
  composer: ChatComposerState
  composerHost: HTMLElement | null
}

export interface ChatWorkspaceActions {
  setMode: (mode: AiChatViewMode) => void
  addModel: (id: string) => void
  removeModel: (id: string) => void
  reorderModel: (source: string, target: string) => void
  setDraft: (value: string) => void
  appendImages: (files: File[]) => void
  removeAttachment: (id: string) => void
  send: () => void
  flush: () => Promise<boolean>
}
