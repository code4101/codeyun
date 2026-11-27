import React, { useEffect, useRef } from 'react'
import { Controls, ReactFlow, useReactFlow, type Edge, type Node } from '@xyflow/react'
import { RoutedGraphEdge } from '@/components/RoutedGraphEdge'
import '@xyflow/react/dist/style.css'
import './sceneRelationGraph.css'

interface Props {
  nodes: Node[]
  edges: Edge[]
  layoutReady: boolean
  onSelectNode(node: Node): void
  onSelectEdge(edge: Edge): void
}

const edgeTypes = { elk: RoutedGraphEdge }
const options = { hideAttribution: true }

function FitInitialLayout({ ready }: { ready: boolean }) {
  const { fitView, viewportInitialized } = useReactFlow()
  const fitted = useRef(false)
  useEffect(() => {
    if (!ready || !viewportInitialized || fitted.current) return
    // ELK updates positions after the fallback layout has already been measured.
    const frame = requestAnimationFrame(() => {
      fitted.current = true
      void fitView()
    })
    return () => cancelAnimationFrame(frame)
  }, [ready, viewportInitialized, fitView])
  return null
}

export function SceneRelationGraph({ nodes, edges, layoutReady, onSelectNode, onSelectEdge }: Props) {
  return <ReactFlow nodes={nodes} edges={edges} edgeTypes={edgeTypes} proOptions={options}
    nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}
    zoomOnScroll={false} panOnScroll={false} panOnDrag={false} preventScrolling={false}
    minZoom={0.45} maxZoom={1.25} deleteKeyCode={null}
    onNodeClick={(_event, node) => onSelectNode(node)}
    onEdgeClick={(_event, edge) => onSelectEdge(edge)}>
    <FitInitialLayout ready={layoutReady} />
    <Controls showInteractive={false} />
  </ReactFlow>
}
