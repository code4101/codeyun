import React, { type CSSProperties } from 'react'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { NoteFormIcon, NoteProgressOutline } from '../components/NoteVisuals'
import type { NoteProgress } from '../noteProgress'
import './starGraphNode.css'

export type StarGraphNodeData = {
  title: string
  note_form?: string | null
  nodeStyle: CSSProperties
  titleStyle: CSSProperties
  progress?: NoteProgress
}

export type StarGraphNodeType = Node<StarGraphNodeData, 'custom'>

const sides = [
  ['t', Position.Top],
  ['b', Position.Bottom],
  ['l', Position.Left],
  ['r', Position.Right],
] as const

export function StarGraphNode({ data, isConnectable }: NodeProps<StarGraphNodeType>) {
  return <div className="custom-note-node" style={data.nodeStyle}>
    {sides.map(([side, position]) => (
      <React.Fragment key={side}>
        <Handle id={`${side}-t`} position={position} type="target" isConnectable={isConnectable} isConnectableStart={false} />
        <Handle id={`${side}-s`} position={position} type="source" isConnectable={isConnectable} isConnectableEnd={false} />
      </React.Fragment>
    ))}
    <div className="node-content">
      <div className="node-title" style={data.titleStyle}>
        <NoteFormIcon form={data.note_form} />
        <span className="node-title-text">{data.title || 'Untitled'}</span>
      </div>
    </div>
    {data.progress && <NoteProgressOutline progress={data.progress} />}
  </div>
}
