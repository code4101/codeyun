import type { ResourceNode } from '@/components/resource-explorer/resourceTree'

export interface WorkbenchSurfaces {
  conversation: HTMLDivElement | null
  navigation: HTMLDivElement | null
  execution: HTMLDivElement | null
}

export interface WorkbenchFrameModel {
  nodes: ResourceNode[]
  projectIds: Map<string, string>
  activeIds: Set<string>
  tabs: { id: string; title: string }[]
  selected: string
  open: (id: string) => void
  close: (id: string) => void
  move: (id: string, before: string) => void
  toggle: (nodes: ResourceNode[], expanded: boolean) => void
  newChat: (projectId?: string) => void
  command: (name: string) => void
}
