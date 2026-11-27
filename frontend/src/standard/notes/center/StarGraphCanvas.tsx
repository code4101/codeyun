import React, { useLayoutEffect, useSyncExternalStore } from 'react'
import {
  Background, Controls, ReactFlow, ReactFlowProvider, useNodesInitialized, useReactFlow, useUpdateNodeInternals,
  type Connection, type Edge, type Node, type OnEdgesChange, type OnNodesChange, type XYPosition,
} from '@xyflow/react'
import { StarGraphNode, type StarGraphNodeData } from '@/features/notes/graph/StarGraphNode'
import { RoutedGraphEdge, type RoutedGraphEdgeData } from '@/components/RoutedGraphEdge'
import { NoteCreateMenu } from '@/features/notes/components/NoteCreateMenu'
import type { LayoutGraphNode } from '@/features/notes/graph/layoutGraphTypes'
import { StarGraphFilters, type StarGraphFiltersProps } from './StarGraphFilters'
import type { StarGraphViewState } from './starGraphOutlet'
import '@xyflow/react/dist/style.css'
import './starGraphCanvas.css'

export type StarFlowNode = Node<StarGraphNodeData & NonNullable<LayoutGraphNode['data']>, 'custom'>
export type StarFlowEdge = Edge<RoutedGraphEdgeData, 'elk'>

export interface StarGraphCanvasProps {
  nodes: StarFlowNode[]
  edges: StarFlowEdge[]
  onlyVisible: boolean
  active: boolean
  busy: boolean
  hasSelectedEdge: boolean
  mode?: 'global' | 'planetary' | 'satellite'
  filters?: StarGraphFiltersProps
  onDeleteEdge: () => void
  onRelayout: () => void
  onCreate: (format: 'html' | 'plate') => void
  onRefresh: () => void
  onNodesChange: OnNodesChange<StarFlowNode>
  onEdgesChange: OnEdgesChange<StarFlowEdge>
  onNodeClick: (id: string) => void
  onEdgeClick: (id: string) => void
  onPaneClick: () => void
  onPaneDoubleClick: (position: XYPosition) => void
  onDrag: (nodes: StarFlowNode[], finished: boolean) => void
  onConnect: (connection: Connection) => void
  onInitialized: (value: boolean) => void
}

const nodeTypes = { custom: StarGraphNode }
const edgeTypes = { elk: RoutedGraphEdge }

function StarCanvas({ props, view }: { props: StarGraphCanvasProps; view: StarGraphViewState }) {
  const graph = useReactFlow<StarFlowNode, StarFlowEdge>()
  const initialized = useNodesInitialized()
  const updateHandles = useUpdateNodeInternals()
  useLayoutEffect(() => view.bindHandleUpdater(updateHandles), [view, updateHandles])
  useLayoutEffect(() => props.onInitialized(initialized), [props.onInitialized, initialized])

  return <div data-star-graph-canvas className="star-graph-canvas" onDoubleClick={event => {
    if (!props.active || !(event.target instanceof Element)) return
    if (!event.target.closest('.react-flow__pane') || event.target.closest('.react-flow__node, .react-flow__edge')) return
    props.onPaneDoubleClick(graph.screenToFlowPosition({ x: event.clientX, y: event.clientY }))
  }}>
    <ReactFlow<StarFlowNode, StarFlowEdge> nodes={props.nodes} edges={props.edges}
      nodeTypes={nodeTypes} edgeTypes={edgeTypes} onlyRenderVisibleElements={props.onlyVisible}
      minZoom={0.2} maxZoom={4} zoomOnDoubleClick={false}
      deleteKeyCode={props.active ? ['Backspace', 'Delete'] : null}
      onBeforeDelete={async ({ edges }) => ({ nodes: [], edges: edges.filter(edge => edge.selected) })}
      onNodesChange={props.onNodesChange} onEdgesChange={props.onEdgesChange}
      onNodeClick={(_event, node) => props.onNodeClick(node.id)}
      onEdgeClick={(_event, edge) => props.onEdgeClick(edge.id)}
      onPaneClick={props.onPaneClick}
      onNodeDrag={(_event, node, nodes) => props.onDrag(nodes.length ? nodes : [node], false)}
      onNodeDragStop={(_event, node, nodes) => props.onDrag(nodes.length ? nodes : [node], true)}
      onConnect={props.onConnect}>
      <Background />
      <Controls />
    </ReactFlow>
    <div className="star-graph-toolbar">
      {props.hasSelectedEdge && <button type="button" className="delete-star-edge" onClick={props.onDeleteEdge}>删除选中边</button>}
      <button type="button" aria-busy={props.busy} disabled={props.busy} onClick={props.onRelayout}>重新排版</button>
      <NoteCreateMenu active={props.active} create={props.onCreate} />
    </div>
    {props.mode && props.mode !== 'global' && <div className="star-graph-mode" data-mode={props.mode}>
      <span>{props.mode === 'satellite' ? '卫星图 (Satellite View)' : '行星图 (Planetary View)'}</span>
      <button type="button" disabled={props.busy} onClick={props.onRefresh}>刷新</button>
    </div>}
  </div>
}

export default function StarGraphCanvas({ view }: { view: StarGraphViewState }) {
  const props = useSyncExternalStore(view.subscribe, view.getSnapshot)
  if (!props) return null
  return <>
    <ReactFlowProvider><StarCanvas props={props} view={view} /></ReactFlowProvider>
    {props.filters && <StarGraphFilters {...props.filters} />}
  </>
}
