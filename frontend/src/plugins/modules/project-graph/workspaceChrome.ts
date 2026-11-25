import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import type { GraphShareDialogProps } from './GraphShareDialog'

export interface GraphWorkspaceChrome {
  menuHost: HTMLElement | null
  items: WorkspaceMenuItem[]
  busy: boolean
  refresh: () => void
  select: (id: string) => void
  sharing?: GraphShareDialogProps
  documentSharing?: {
    noteRef: string
    graphs: { id: string; title: string }[]
    onClose: () => void
    onSaved: () => void
  }
}

export interface GraphWorkspaceHandle {
  prepareNavigation: (path: string) => Promise<boolean>
  setLocation: (path: string) => Promise<void>
  unmount: () => void
}
