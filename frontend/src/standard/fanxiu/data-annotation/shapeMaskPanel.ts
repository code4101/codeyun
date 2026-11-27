export type ShapeMaskTarget = 'image' | 'ocr'
export type ShapeMaskCaptureMode = 'single' | 'burst'
export type ShapeMaskAlgorithm = 'difference' | 'background' | 'ai'
export type ShapeMaskManualTool = 'erase' | 'restore'

export interface ShapeMaskPanel {
  target: ShapeMaskTarget
  capture: ShapeMaskCaptureMode
  algorithm: ShapeMaskAlgorithm
  tool: ShapeMaskManualTool
  frames: number
  threshold: number
  brush: number
  live: string
  result: string
  running: boolean
  aiRunning: boolean
  manual: boolean
  space: boolean
  panning: boolean
  canSave: boolean
  canUndo: boolean
  canRedo: boolean
  close(): void
  save(): void
  reset(): void
  run(): void
  toggleManual(): void
  undo(): void
  redo(): void
  setCapture(value: ShapeMaskCaptureMode): void
  setAlgorithm(value: ShapeMaskAlgorithm): void
  setTool(value: ShapeMaskManualTool): void
  setThreshold(value: number): void
  setBrush(value: number): void
  setSpace(value: boolean): void
  bindCanvas(wrap: HTMLDivElement | null, canvas: HTMLCanvasElement | null): void
  wheel(event: WheelEvent): void
  pointerDown(event: PointerEvent): void
  pointerMove(event: PointerEvent): void
  pointerUp(event: PointerEvent): void
}
