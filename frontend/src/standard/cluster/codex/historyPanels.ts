import type { HistorySource, HistoryThread } from './historyIndex'

export interface HistoryPanelState {
  source: HistorySource | null
  threads: readonly HistoryThread[]
  selected: HistoryThread | null
  refresh: number
}

export interface HistoryPanelTargets {
  workload: HTMLElement
  detail: HTMLElement
}

export type ThreadSurfaces = Record<string, Record<string, string>>

export interface MountedHistoryPanels {
  update: (state: HistoryPanelState) => void
  unmount: () => void
}
