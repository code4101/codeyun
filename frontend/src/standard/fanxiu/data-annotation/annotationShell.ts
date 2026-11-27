export type AnnotationShellTarget =
  | 'live' | 'toolbar' | 'assetTree' | 'recognitionTree' | 'details'
  | 'screenshot' | 'shapeTree' | 'inspector' | 'sceneGraph'

export interface AnnotationShellState {
  panelStyle: { [key: string]: string }
  recognition: {
    status: 'error' | 'loading' | 'missing' | 'ready'
    error: string
    missing: boolean
    hasIssues: boolean
  } | null
  menu: {
    x: number
    y: number
    reset?: () => void
    remove?: () => void
  } | null
  editor: 'evidence' | 'image' | 'empty'
  showInspector: boolean
  showSceneGraph: boolean
}
