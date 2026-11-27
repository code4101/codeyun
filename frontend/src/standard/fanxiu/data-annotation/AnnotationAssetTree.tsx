import React, { type CSSProperties } from 'react'
import { AnnotationTree, type AnnotationTreeRow, type AnnotationTreeSurface } from './AnnotationTree'

export interface AnnotationAssetRow extends AnnotationTreeRow<AnnotationAssetRow> {
  title: string
  tip: string
  type: 'folder' | 'image'
  mark?: string
  titleStyle?: CSSProperties
}

export interface AnnotationAssetTreeSurface extends AnnotationTreeSurface<AnnotationAssetRow> {
  rename: (id: string) => void
}

export default function AnnotationAssetTree({ surface }: { surface: AnnotationAssetTreeSurface }) {
  return <AnnotationTree surface={surface} label="资产树" className="asset-tree" selectOnArrow renderRow={asset =>
    <span className="asset-tree-node" title={asset.tip}
      onDoubleClick={event => { event.stopPropagation(); surface.rename(asset.id) }}>
      {asset.type === 'folder'
        ? <svg aria-hidden="true" viewBox="0 0 1024 1024" width="1em" height="1em" fill="currentColor">
          <path d="M128 192v640h768V320H485.76L357.504 192zm-32-64h287.872l128.384 128H928a32 32 0 0 1 32 32v576a32 32 0 0 1-32 32H96a32 32 0 0 1-32-32V160a32 32 0 0 1 32-32" />
        </svg>
        : <span className="asset-node-id">{asset.mark}</span>}
      <span className="asset-node-title" style={asset.titleStyle}>{asset.title}</span>
    </span>
  } />
}
