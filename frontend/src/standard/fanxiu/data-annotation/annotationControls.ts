import type { AnnotationShellTarget } from './annotationShell'
import type { BrowserQuery } from '@/router/resolveCompatibility'
import type { Edge, Node } from '@xyflow/react'

export type AnnotationMode = 'off' | 'live' | 'control'
export type AnnotationRotation = '0' | '90' | '180' | '270'

export interface AnnotationControls {
  mode: AnnotationMode
  resolution: string
  trim: string
  rotation: AnnotationRotation
  scale: number
  fps: number
  actualFps: string
  status: string
  connecting: boolean
  connected: boolean
  recording: boolean
  setMode: (mode: AnnotationMode) => void
  setTrim: (trim: string) => void
  applyTrim: () => void
  setRotation: (rotation: AnnotationRotation) => void
  setScale: (scale: number) => void
  setFps: (fps: number) => void
  toggleRecording: () => void
}

export interface AnnotationWorkspaceHandle {
  bindTarget: (slot: AnnotationShellTarget, node: HTMLDivElement | null) => void
  flush: () => Promise<boolean>
  setQuery: (query: BrowserQuery) => void
  unmount: () => void
}

export interface AnnotationImageCompare {
  title: string
  load(signal: AbortSignal): Promise<{ saved: string; live: string }>
}

export type SceneRelationTab = 'recognition' | 'jump'

export interface AnnotationSceneGraph {
  target: HTMLElement
  graphKey: string
  tab: SceneRelationTab
  selectTab(tab: SceneRelationTab): void
  nodes: Node[]
  edges: Edge[]
  layoutReady: boolean
  emptyText: string
  selectNode(node: Node): void | Promise<void>
  selectEdge(edge: Edge): void
}

export interface AnnotationBurstPanel {
  running: boolean
  importing: boolean
  clearing: boolean
  loading: boolean
  saved: number
  skipped: number
  total: number
  page: number
  pageSize: number
  items: ReadonlyArray<{ filename: string }>
  selected: readonly string[]
  previews: Readonly<Record<string, string>>
  toggleCapture(): void
  saveSelected(): void
  refresh(): void
  close(): void
  clear(): void
  toggleSelection(filename: string): void
  changePage(page: number): void
}
