import React, { useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { AnnotationTree, type AnnotationTreeRow, type AnnotationTreeSurface } from './AnnotationTree'
import type { RecognitionOpsTreeNode } from './recognitionOpsModel'

export interface AnnotationShapeRow extends AnnotationTreeRow<AnnotationShapeRow> {
  title: string
  tip: string
  className: string
}

export interface AnnotationShapeTreeSurface extends AnnotationTreeSurface<AnnotationShapeRow> {
  imageId: string
}

export interface AnnotationRecognitionTreeSurface {
  target: HTMLElement
  rows: RecognitionOpsTreeNode[]
  selectedIssueId: string | null
  selectIssue: (id: string) => void
}

interface RecognitionRow extends AnnotationTreeRow<RecognitionRow> {
  label: string
  type: RecognitionOpsTreeNode['type']
}

function recognitionRows(rows: RecognitionOpsTreeNode[], collapsed: ReadonlySet<string>): RecognitionRow[] {
  return rows.map(row => ({
    id: row.id,
    label: row.label,
    type: row.type,
    expanded: !collapsed.has(row.id),
    children: recognitionRows(row.children ?? [], collapsed),
  }))
}

function RecognitionTree({ surface }: { surface: AnnotationRecognitionTreeSurface }) {
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(() => new Set())
  const rows = useMemo(() => recognitionRows(surface.rows, collapsed), [surface.rows, collapsed])
  const selectedId = surface.selectedIssueId ? `issue:${surface.selectedIssueId}` : null
  return <AnnotationTree label="识别运维树" className="recognition-ops-tree" highlightCurrent={false}
    surface={{
      target: surface.target,
      rows,
      selectedId,
      select: id => {
        const selected = surface.rows.flatMap(row => row.children ?? []).find(row => row.id === id)
        if (selected?.issueId) surface.selectIssue(selected.issueId)
      },
      expand: (id, expanded) => setCollapsed(previous => {
        const next = new Set(previous)
        if (expanded) next.delete(id)
        else next.add(id)
        return next
      }),
    }}
    renderRow={row => <span title={row.label}
      className={['recognition-ops-node', row.type === 'issue' && 'is-issue', selectedId === row.id && 'is-selected'].filter(Boolean).join(' ')}>
      {row.label}
    </span>}
  />
}

export default function AnnotationDetailTrees({ shape, recognition }: {
  shape: AnnotationShapeTreeSurface | null
  recognition: AnnotationRecognitionTreeSurface | null
}) {
  return <>
    {shape && createPortal(
      <AnnotationTree key={shape.imageId} surface={shape} label="形状树" className="shape-tree" blankContextMenu
        renderRow={row => <span className={row.className} title={row.tip}>{row.title}</span>} />,
      shape.target,
    )}
    {recognition && createPortal(<RecognitionTree surface={recognition} />, recognition.target)}
  </>
}
