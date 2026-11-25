export type GraphSide = 'top' | 'bottom' | 'left' | 'right'

export interface LayoutGraphNode {
  id: string
  position: { x: number; y: number }
  sourcePosition?: GraphSide
  targetPosition?: GraphSide
  data?: {
    weight?: number
    node_type?: string | null
    weight_mode?: string | null
    start_at?: number
  }
}

export interface LayoutGraphEdge {
  id: string
  source: string
  target: string
  sourceHandle?: string | null
  targetHandle?: string | null
  data?: Record<string, unknown>
}
