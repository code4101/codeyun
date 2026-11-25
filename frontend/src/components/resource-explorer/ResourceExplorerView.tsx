import React, { Fragment, useLayoutEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'
import { ResourceFileIcon } from './ResourceFileIcon'
import { resourceIndex, resourceRows, type ResourceNode, type ResourceRow } from './resourceTree'
import './resourceExplorer.css'

export type ResourceCommand = 'rename' | 'delete' | 'cut' | 'copy' | 'paste' | 'cancel' | 'new-file' | 'new-folder'
export interface ResourceExplorerProps {
  nodes: ResourceNode[]
  selectedId?: string
  compactFolders?: boolean
  label?: string
  multiSelect?: boolean
  cutIds?: string[]
  canDrag?: (node: ResourceNode) => boolean
  canDrop?: (source: ResourceNode, target: ResourceNode | null) => boolean
  onOpen?: (node: ResourceNode) => void
  onToggle?: (path: ResourceNode[], expanded: boolean, reason?: 'drag-hover') => void
  onRetry?: (node: ResourceNode) => void
  onContextMenu?: (event: globalThis.MouseEvent, node: ResourceNode, selection: ResourceNode[]) => void
  onMove?: (sources: ResourceNode[], target: ResourceNode | null) => void
  onCommand?: (command: ResourceCommand, selection: ResourceNode[], target: ResourceNode | null) => void
  onSelection?: (nodes: ResourceNode[]) => void
  renderFileIcon?: (row: ResourceRow) => ReactNode
  renderLabel?: (row: ResourceRow) => ReactNode
  renderActions?: (row: ResourceRow) => ReactNode
}

function keyboardCommand(event: KeyboardEvent, row: boolean): ResourceCommand | undefined {
  if (event.key === 'Escape') return 'cancel'
  if (row && event.key === 'F2') return 'rename'
  if (row && event.key === 'Delete') return 'delete'
  if (!event.ctrlKey && !event.metaKey) return
  switch (event.key.toLowerCase()) {
    case 'v': return 'paste'
    case 'n': return event.shiftKey ? 'new-folder' : 'new-file'
    case 'c': return row ? 'copy' : undefined
    case 'x': return row ? 'cut' : undefined
  }
}

export function ResourceExplorerView(props: ResourceExplorerProps) {
  const { nodes, selectedId, compactFolders = true, label = '资源管理器', multiSelect, cutIds } = props
  const { canDrag, canDrop, onOpen, onToggle, onRetry, onContextMenu, onMove, onSelection, onCommand } = props
  const rows = useMemo(() => resourceRows(nodes, compactFolders), [nodes, compactFolders])
  const index = useMemo(() => resourceIndex(nodes), [nodes])
  const root = useRef<HTMLDivElement>(null)
  const [focusedId, setFocusedId] = useState('')
  const selected = useRef<string[]>(selectedId ? [selectedId] : [])
  const [selectionIds, setSelectionIds] = useState(selected.current)
  const anchorId = useRef('')
  const drag = useRef<{ sources: ResourceNode[]; target: string | null; timer?: ReturnType<typeof setTimeout> }>({ sources: [], target: null })
  const [dragged, setDragged] = useState<ResourceNode[]>([])
  const [dropTarget, setDropTarget] = useState<string | null>(null)

  function selection(ids = selected.current): ResourceNode[] {
    return ids.flatMap(id => {
      const node = index.get(id)?.node
      return node ? [node] : []
    })
  }

  function updateSelection(ids: string[], notify: boolean) {
    selected.current = ids
    setSelectionIds(ids)
    if (notify) onSelection?.(selection(ids))
  }

  useLayoutEffect(() => {
    if (selectedId && !selected.current.includes(selectedId)) updateSelection([selectedId], false)
  }, [selectedId])
  useLayoutEffect(() => () => clearTimeout(drag.current.timer), [])

  function select(row: ResourceRow, event?: MouseEvent | KeyboardEvent) {
    let ids = [row.node.id]
    if (multiSelect && event?.shiftKey) {
      const from = rows.findIndex(item => item.id === anchorId.current)
      const to = rows.findIndex(item => item.id === row.id)
      ids = rows.slice(Math.max(0, Math.min(from, to)), Math.max(from, to) + 1).map(item => item.node.id)
    } else {
      if (multiSelect && (event?.ctrlKey || event?.metaKey)) {
        ids = selected.current.includes(row.node.id) ? selected.current.filter(id => id !== row.node.id) : [...selected.current, row.node.id]
      }
      anchorId.current = row.id
    }
    setFocusedId(row.id)
    updateSelection(ids, true)
  }

  function destination(target: ResourceNode | null) {
    return target?.kind === 'file' ? index.get(target.id)?.parent ?? null : target
  }

  function activate(row: ResourceRow, event?: MouseEvent) {
    select(row, event)
    if (multiSelect && (event?.ctrlKey || event?.metaKey || event?.shiftKey)) return
    if (row.node.kind === 'file') onOpen?.(row.node)
    else onToggle?.(row.path, !row.expanded)
  }

  function focus(id?: string, event?: KeyboardEvent) {
    const at = rows.findIndex(row => row.id === id)
    const row = rows[at]
    if (!row) return
    setFocusedId(row.id)
    if (multiSelect && !(event?.ctrlKey || event?.metaKey)) select(row, event)
    root.current?.querySelectorAll<HTMLElement>('[role="treeitem"]')[at]?.focus()
  }

  function keydown(event: KeyboardEvent, row?: ResourceRow, rowIndex = -1) {
    if (event.target !== event.currentTarget) return
    if (multiSelect) {
      const command = keyboardCommand(event, !!row)
      const selectAll = row && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a'
      if (command || selectAll) {
        event.preventDefault()
        event.stopPropagation()
        if (selectAll) updateSelection(rows.map(item => item.node.id), true)
        if (command) {
          if (row && !selection().length) select(row)
          onCommand?.(command, selection(), destination(row?.node ?? null))
          if (command === 'cancel') resetDrag()
        }
        return
      }
    }
    if (!row) return
    const { key } = event
    if (key === 'Enter' || key === ' ') { event.preventDefault(); activate(row); return }
    if (!['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(key)) return
    event.preventDefault()
    event.stopPropagation()
    if (key === 'ArrowDown') focus(rows[Math.min(rowIndex + 1, rows.length - 1)]?.id, event)
    else if (key === 'ArrowUp') focus(rows[Math.max(rowIndex - 1, 0)]?.id, event)
    else if (key === 'Home') focus(rows[0]?.id, event)
    else if (key === 'End') focus(rows[rows.length - 1]?.id, event)
    else if (key === 'ArrowLeft') {
      if (row.node.kind === 'directory' && row.expanded) onToggle?.(row.path, false)
      else focus(row.parentId)
    } else if (row.node.kind === 'directory') {
      if (!row.expanded) onToggle?.(row.path, true)
      else if (rows[rowIndex + 1]?.parentId === row.id) focus(rows[rowIndex + 1]?.id)
    }
  }

  function startDrag(event: DragEvent, node: ResourceNode) {
    if (!canDrag?.(node) || !event.dataTransfer) { event.preventDefault(); return }
    if (!selected.current.includes(node.id)) updateSelection([node.id], false)
    const sources = (multiSelect ? selection() : [node]).filter(item => canDrag(item))
    drag.current.sources = sources
    setDragged(sources)
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('application/x-codeyun-resource', node.id)
  }

  function changeDropTarget(value: string | null) {
    clearTimeout(drag.current.timer)
    drag.current.target = value
    setDropTarget(value)
  }

  function resetDrag() {
    drag.current.sources = []
    setDragged([])
    changeDropTarget(null)
  }

  function leave(event: DragEvent) {
    if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget)) return
    changeDropTarget(null)
  }

  function accepts(target: ResourceNode | null) {
    return drag.current.sources.length > 0 && drag.current.sources.every(source => !!canDrop?.(source, target))
  }

  function dragOver(event: DragEvent, target: ResourceNode | null) {
    event.stopPropagation()
    const parent = destination(target)
    if (!accepts(parent)) {
      changeDropTarget(null)
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'none'
      return
    }
    event.preventDefault()
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
    const id = parent?.id ?? ''
    if (drag.current.target === id) return
    changeDropTarget(id)
    const row = rows.find(item => item.node.id === id)
    if (row && !row.expanded) drag.current.timer = setTimeout(() => onToggle?.(row.path, true, 'drag-hover'), 650)
  }

  function drop(event: DragEvent, target: ResourceNode | null) {
    event.stopPropagation()
    const parent = destination(target)
    if (accepts(parent)) {
      event.preventDefault()
      onMove?.(drag.current.sources, parent)
    }
    resetDrag()
  }

  const tabId = rows.find(row => row.id === focusedId)?.id
    ?? rows.find(row => row.path.some(node => node.id === selectedId))?.id ?? rows[0]?.id

  return <div ref={root} className={`resource-tree${dropTarget === '' ? ' root-drop-target' : ''}`} role="tree"
    tabIndex={multiSelect ? -1 : undefined} aria-label={label} aria-multiselectable={multiSelect || undefined}
    onKeyDown={event => keydown(event)} onClick={event => {
      if (event.target !== event.currentTarget) return
      updateSelection([], true)
      event.currentTarget.focus()
    }} onDragOver={event => dragOver(event, null)} onDrop={event => drop(event, null)} onDragLeave={leave}>
    {rows.map((row, index) => {
      const directory = row.node.kind === 'directory'
      const classes = ['resource-row', dropTarget === destination(row.node)?.id && 'drop-target',
        dragged.some(node => node.id === row.node.id) && 'dragging', cutIds?.includes(row.node.id) && 'cut'].filter(Boolean).join(' ')
      const chosen = row.path.some(node => (!multiSelect && node.id === selectedId) || selectionIds.includes(node.id))
      const statusStyle = { paddingLeft: `${24 + row.depth * 16}px` }
      return <Fragment key={row.id}>
        <div className={classes} role="treeitem" data-kind={row.node.kind} aria-level={row.depth + 1}
          aria-expanded={directory ? row.expanded : undefined} aria-selected={chosen} tabIndex={row.id === tabId ? 0 : -1}
          title={row.label} style={{ paddingLeft: `${4 + row.depth * 16}px` }}
          onFocus={event => { if (event.target === event.currentTarget) setFocusedId(row.id) }}
          onClick={event => activate(row, event)} onKeyDown={event => keydown(event, row, index)}
          draggable={canDrag?.(row.node) ?? false}
          onDragStart={event => startDrag(event, row.node)} onDragEnd={resetDrag}
          onDragOver={event => dragOver(event, row.node)} onDragLeave={leave} onDrop={event => drop(event, row.node)}
          onContextMenu={event => {
            if (!selected.current.includes(row.node.id)) select(row)
            onContextMenu?.(event.nativeEvent, row.node, selection())
          }}>
          <span className="row-leading">{directory
            ? <svg className={`chevron${row.expanded ? ' expanded' : ''}`} viewBox="0 0 16 16" aria-hidden="true"><path d="m6 3 5 5-5 5" /></svg>
            : props.renderFileIcon ? props.renderFileIcon(row) : <ResourceFileIcon name={row.node.name} />}</span>
          <span className="row-label">{props.renderLabel ? props.renderLabel(row) : row.label}</span>
          {props.renderActions?.(row)}
        </div>
        {row.expanded && (row.node.loading
          ? <div className="status" role="status" style={statusStyle}>加载中…</div>
          : row.node.error && <button type="button" className="status retry" style={statusStyle} onClick={() => onRetry?.(row.node)}>{row.node.error}</button>)}
      </Fragment>
    })}
    {!!dragged.length && <div className={`root-drop${dropTarget === '' ? ' drop-target' : ''}`}
      onDragOver={event => dragOver(event, null)} onDrop={event => drop(event, null)}>移到根目录</div>}
  </div>
}
