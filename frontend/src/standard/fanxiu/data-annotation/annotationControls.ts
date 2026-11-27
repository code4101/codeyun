import type { BrowserQuery } from '@/router/resolveCompatibility'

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
  openMacroSettings: () => void
}

export interface AnnotationWorkspaceHandle {
  flush: () => Promise<boolean>
  setQuery: (query: BrowserQuery) => void
  unmount: () => void
}
