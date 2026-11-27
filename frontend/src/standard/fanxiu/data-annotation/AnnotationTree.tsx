import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type ReactNode } from 'react'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import type { TreeDropPosition } from './annotationTreeOrder'
import './annotationTree.css'

export interface AnnotationTreeRow<T> {
  id: string
  children: T[]
  expanded: boolean
  matches?: boolean
  toggleOnSelect?: boolean
}

export interface AnnotationTreeSurface<T> {
  target: HTMLElement
  rows: T[]
  selectedId: string | null
  focusRequest?: { id: string } | null
  select: (id: string, event?: MouseEvent) => void
  expand: (id: string, expanded: boolean) => void
  contextMenu?: (event: MouseEvent, id: string | null) => void
  drop?: (sourceId: string, targetId: string, position: TreeDropPosition) => void
}

interface TreeRow<T> {
  data: T
  ancestors: string[]
  previousId?: string
  nextId?: string
  children: TreeRow<T>[]
}

function projectRows<T extends AnnotationTreeRow<T>>(rows: T[], ancestors: string[] = []): TreeRow<T>[] {
  return rows.flatMap((data, index) => {
    const children = projectRows(data.children, [...ancestors, data.id])
    return data.matches !== false || children.length ? [{
      data, ancestors, children, previousId: rows[index - 1]?.id, nextId: rows[index + 1]?.id,
    }] : []
  })
}

function visibleRows<T extends AnnotationTreeRow<T>>(rows: TreeRow<T>[]): TreeRow<T>[] {
  return rows.flatMap(row => row.data.expanded ? [row, ...visibleRows(row.children)] : [row])
}

function dropPosition<T extends AnnotationTreeRow<T>>(sourceId: string, row: TreeRow<T>, ratio: number): TreeDropPosition | null {
  if (sourceId === row.data.id || row.ancestors.includes(sourceId)) return null
  const prev = row.previousId !== sourceId
  const next = row.nextId !== sourceId
  const inner = !row.data.children.some(child => child.id === sourceId)
  if (prev && ratio < (inner ? 0.25 : next ? 0.45 : 1)) return 'prev'
  if (next && ratio > (inner ? 0.75 : prev ? 0.55 : 0)) return 'next'
  return inner ? 'inner' : null
}

export function AnnotationTree<T extends AnnotationTreeRow<T>>({ surface, label, className, renderRow,
  selectOnArrow = false, highlightCurrent = true, blankContextMenu = false,
}: {
  surface: AnnotationTreeSurface<T>
  label: string
  className: string
  renderRow: (row: T) => ReactNode
  selectOnArrow?: boolean
  highlightCurrent?: boolean
  blankContextMenu?: boolean
}) {
  const { focusRequest, selectedId, drop, contextMenu } = surface
  const tree = useRef<HTMLDivElement>(null)
  const source = useRef<string | null>(null)
  const [focusedId, setFocusedId] = useState<string | null>(null)
  const [dragTarget, setDragTarget] = useState<{ id: string; position: TreeDropPosition } | null>(null)
  const visible = useMemo(() => visibleRows(projectRows(surface.rows)), [surface.rows])
  const tabId = visible.find(row => row.data.id === focusedId)?.data.id ?? visible[0]?.data.id
  const hasContextMenu = Boolean(contextMenu)

  function rowElement(id: string) {
    return tree.current?.querySelector<HTMLElement>(`[data-key="${CSS.escape(id)}"]`)
  }

  useEffect(() => {
    if (tree.current && hasContextMenu) {
      return registerContextMenuSurface(tree.current, { selector: blankContextMenu ? undefined : '.annotation-tree-row' })
    }
  }, [hasContextMenu, blankContextMenu])

  useLayoutEffect(() => {
    if (focusRequest) rowElement(focusRequest.id)?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [focusRequest])

  function selectRow(row: T, event?: MouseEvent) {
    surface.select(row.id, event)
    if (row.toggleOnSelect) surface.expand(row.id, !row.expanded)
  }

  function navigate(event: KeyboardEvent<HTMLDivElement>, row: T, index: number) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault()
      const offset = event.key === 'ArrowUp' ? -1 : 1
      const next = visible[(index + offset + visible.length) % visible.length].data.id
      rowElement(next)?.focus()
      if (selectOnArrow) surface.select(next)
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault()
      selectRow(row)
    }
  }

  function resetDrag() {
    source.current = null
    setDragTarget(null)
  }

  function targetPosition(event: DragEvent<HTMLDivElement>, row: TreeRow<T>) {
    if (!drop || source.current === null) return null
    const bounds = event.currentTarget.getBoundingClientRect()
    return dropPosition(source.current, row, (event.clientY - bounds.top) / bounds.height)
  }

  return <div ref={tree} className={`annotation-tree ${className}`} role="tree" aria-label={label}
    data-highlight-current={highlightCurrent}
    onContextMenu={blankContextMenu ? event => {
      if (event.target instanceof Element && !event.target.closest('.annotation-tree-row')) {
        event.preventDefault()
        contextMenu?.(event.nativeEvent, null)
      }
    } : undefined}
    onDragLeave={event => {
      if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragTarget(null)
    }}>
    {visible.map((row, index) => {
      const { data, ancestors } = row
      const hasChildren = data.children.length > 0
      return <div key={data.id} role="treeitem" data-key={data.id} aria-level={ancestors.length + 1}
        aria-expanded={hasChildren ? data.expanded : undefined} aria-selected={selectedId === data.id}
        tabIndex={tabId === data.id ? 0 : -1} className="annotation-tree-row"
        style={{ paddingLeft: ancestors.length * 18 }}
        data-drop={dragTarget?.id === data.id ? dragTarget.position : undefined}
        draggable={Boolean(drop)}
        onFocus={() => setFocusedId(data.id)}
        onClick={event => {
          event.currentTarget.focus({ preventScroll: true })
          selectRow(data, event.nativeEvent)
        }}
        onKeyDown={event => navigate(event, data, index)}
        onContextMenu={contextMenu ? event => contextMenu(event.nativeEvent, data.id) : undefined}
        onDragStart={event => {
          if (!drop) return
          event.dataTransfer.effectAllowed = 'move'
          event.dataTransfer.setData('text/plain', '')
          source.current = data.id
        }}
        onDragOver={event => {
          const position = targetPosition(event, row)
          event.dataTransfer.dropEffect = position ? 'move' : 'none'
          if (position) event.preventDefault()
          setDragTarget(current => position
            ? current?.id === data.id && current.position === position ? current : { id: data.id, position }
            : null)
        }}
        onDrop={event => {
          const position = targetPosition(event, row)
          if (position && source.current !== null && drop) {
            event.preventDefault()
            drop(source.current, data.id, position)
          }
          resetDrag()
        }}
        onDragEnd={resetDrag}>
        <span className="annotation-tree-caret" data-leaf={!hasChildren} data-expanded={data.expanded}
          onClick={hasChildren ? event => {
            event.stopPropagation()
            surface.expand(data.id, !data.expanded)
          } : undefined}>
          <svg aria-hidden="true" viewBox="0 0 1024 1024" width="1em" height="1em" fill="currentColor">
            <path d="M384 192v640l384-320.064z" />
          </svg>
        </span>
        {renderRow(data)}
      </div>
    })}
    {visible.length === 0 && <div className="annotation-tree-empty"><span>No Data</span></div>}
  </div>
}
