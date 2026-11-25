import React from 'react'
import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type Edge, type EdgeProps } from '@xyflow/react'
import { edgePolyline, type EdgeRouteData } from '@/components/edgePolyline'
import './starGraphEdge.css'

export type StarGraphEdgeData = EdgeRouteData & Record<string, unknown>
export type StarGraphEdgeType = Edge<StarGraphEdgeData, 'elk'>

export function StarGraphEdge({
  id, data, label, markerEnd, markerStart, style, interactionWidth,
  sourceX, sourceY, sourcePosition, targetX, targetY, targetPosition,
}: EdgeProps<StarGraphEdgeType>) {
  let route = edgePolyline(data)
  if (!route) {
    const [path, x, y] = getSmoothStepPath({
      sourceX, sourceY, sourcePosition, targetX, targetY, targetPosition, borderRadius: 0,
    })
    route = { path, x, y }
  }
  const text = String(label ?? '').trim()
  return <>
    <BaseEdge id={id} path={route.path} markerStart={markerStart} markerEnd={markerEnd}
      style={style} interactionWidth={interactionWidth} />
    {text && <EdgeLabelRenderer>
      <div className="star-graph-edge-label"
        style={{ transform: `translate(-50%, -50%) translate(${route.x}px, ${route.y}px)` }}>{text}</div>
    </EdgeLabelRenderer>}
  </>
}
