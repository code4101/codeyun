export interface WorkbenchSurfaces {
  conversation: HTMLDivElement | null
  navigation: HTMLDivElement | null
  execution: HTMLDivElement | null
}

export interface WorkbenchFrameModel {
  tabs: { id: string; title: string }[]
  selected: string
  open: (id: string) => void
  close: (id: string) => void
  move: (id: string, before: string) => void
  newChat: (projectId?: string) => void
  command: (name: string) => void
}
