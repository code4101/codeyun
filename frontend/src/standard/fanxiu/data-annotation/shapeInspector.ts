export type ShapeMatchRole = 'off' | 'optional' | 'required'
export type ShapeOcrMatchMode = 'contains' | 'exact' | 'wildcard' | 'regex'
export type ShapeOcrMaskMode = 'inherit-envelope' | 'custom' | 'off' | 'raw-alpha'

export interface ShapeInspectorValues {
  title: string
  description: string
  sceneJumpTarget: string
  loadDirection: 'none' | 'up' | 'down' | 'left' | 'right'
  loadMode: 'continuous' | 'paged'
  loadBoundary: 'bounded' | 'cyclic'
  loadInitialPosition: 'start' | 'unknown'
  floating: boolean
  locked: boolean
  pixelTolerance: number | null
  maskEnabled: boolean
  toleranceEnabled: boolean
  discriminatorEnabled: boolean
  jitterEnabled: boolean
  jitterRadius: number | null
  ocrText: string
  ocrMatchMode: ShapeOcrMatchMode
  ocrMaskMode: ShapeOcrMaskMode
}

export interface ShapeInspectorSurface {
  target: HTMLElement
  imageId: string
  shapeId: string
  group: boolean
  values: ShapeInspectorValues
  roles: Record<'scene' | 'image' | 'ocr', ShapeMatchRole>
  showOcrMaskControls: boolean
  detection: {
    active: boolean
    stopping: boolean
    available: boolean
    loop: boolean
    result: string
    hasDebug: boolean
  }
  edit: (patch: Partial<ShapeInspectorValues>) => void
  normalizeJump: () => void
  cycleRole: (kind: 'scene' | 'image' | 'ocr') => void
  jumpHelp: () => void
  openMask: (kind: 'image' | 'ocr') => void
  openTolerance: () => void
  openDiscriminator: () => void
  detect: () => void
  setDetectionLoop: (enabled: boolean) => void
  openDebug: () => void
}
