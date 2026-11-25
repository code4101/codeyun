import React, { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import type { PdfOutlineEntry } from '@/api/pdfDocuments'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { BookshelfDialog } from '../library/BookshelfDialog'
import { ReaderOutlineLevelOptions } from '../library/ReaderOutlineLevelOptions'
import { activePdfOutline, buildPdfOutline, containsPdfOutlineNode, editPdfOutline, pdfOutlineDescendants,
  visiblePdfOutline, type OutlineDrop, type OutlineNode, type PdfOutlineEdit } from './pdfOutlineTree'
import './pdfOutlinePanel.css'

interface Props {
  entries: PdfOutlineEntry[]
  currentPage: number
  pageCount: number
  canEdit: boolean
  busy: boolean
  error: string
  outlineLevel: number
  splitLevel?: number
  themeClass: string
  onLevel: (level: number) => void
  onSelect: (id: string) => void
  onSave: (entries: PdfOutlineEntry[]) => Promise<void>
  onReload: () => void
  onSearch: (id: string) => void
}

type Row = ReturnType<typeof visiblePdfOutline>[number]
type Menu = { nodeId: string | null; origin: HTMLElement; x: number; y: number }
type Dialog = { kind: 'add'; page: number } | { kind: 'delete'; node: OutlineNode }
type Action = { key: string; label: string; disabled?: boolean; run: () => void }
const PAGE_NUMBERS = 'codeyun.reader.pdf.show-page-numbers'

function showPageNumbersPreference() {
  try { return localStorage.getItem(PAGE_NUMBERS) !== 'false' } catch { return true }
}

function dropPosition(event: DragEvent<HTMLDivElement>): OutlineDrop {
  const rect = event.currentTarget.getBoundingClientRect()
  const ratio = rect.height > 0 ? (event.clientY - rect.top) / rect.height : .5
  return ratio < 1 / 3 ? 'before' : ratio > 2 / 3 ? 'after' : 'inside'
}

export function PdfOutlinePanel(props: Props) {
  const { entries, currentPage, pageCount, outlineLevel, splitLevel, canEdit, busy, error, themeClass } = props
  const { roots, nodes } = useMemo(() => buildPdfOutline(entries), [entries])
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set())
  const [showNumbers, setShowNumbers] = useState(showPageNumbersPreference)
  const [menu, setMenu] = useState<Menu | null>(null)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [title, setTitle] = useState('')
  const [validation, setValidation] = useState('')
  const [editing, setEditing] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const editingId = useRef<string | null>(null)
  const [dragging, setDragging] = useState<string | null>(null)
  const dragId = useRef<string | null>(null)
  const [drop, setDrop] = useState<{ id: string; position: OutlineDrop; x: number; y: number; title: string } | null>(null)
  const pending = useRef(false)
  const clickTimer = useRef<number | undefined>(undefined)
  const panel = useRef<HTMLDivElement>(null)
  const tree = useRef<HTMLDivElement>(null)
  const menuElement = useRef<HTMLDivElement>(null)
  const renameInput = useRef<HTMLInputElement>(null)
  const overflowContent = useRef<HTMLDivElement>(null)
  const formId = useId()
  const split = splitLevel ?? outlineLevel
  const active = nodes.get(activePdfOutline(entries, currentPage) ?? '')
  let visibleActive = active
  while (visibleActive?.parent && split && visibleActive.level >= split - 1) visibleActive = visibleActive.parent
  const rows = useMemo(() => visiblePdfOutline(roots, expanded, split), [roots, expanded, split])
  const branchIds = [...nodes.values()].filter(node => node.children.length).map(node => node.id)
  const canMutate = canEdit && !busy

  useLayoutEffect(() => {
    setExpanded(previous => {
      const next = new Set([...previous].filter(id => nodes.has(id)))
      for (let node = active; node; node = node.parent ?? undefined) {
        if (node.children.length && !/^library-front-matter(?:-\d+)?$/.test(node.id)) next.add(node.id)
      }
      return next
    })
  }, [nodes, active, currentPage])
  useEffect(() => {
    const root = panel.current
    if (root) return registerContextMenuSurface(root)
  }, [])
  useEffect(() => () => window.clearTimeout(clickTimer.current), [])
  useLayoutEffect(() => {
    const outer = tree.current
    const inner = overflowContent.current
    if (!outer || !inner) return
    const measure = () => outer.toggleAttribute('data-overflow', inner.offsetHeight > outer.clientHeight)
    const observer = new ResizeObserver(measure)
    observer.observe(outer)
    observer.observe(inner)
    measure()
    return () => observer.disconnect()
  }, [entries.length > 0])
  useLayoutEffect(() => {
    if (!editing) return
    renameInput.current?.focus()
    renameInput.current?.select()
  }, [editing])
  useLayoutEffect(() => {
    const root = menuElement.current
    if (!menu || !root) return
    const { width, height } = root.getBoundingClientRect()
    root.style.left = `${Math.max(8, Math.min(menu.x, window.innerWidth - width - 8))}px`
    root.style.top = `${Math.max(8, Math.min(menu.y, window.innerHeight - height - 8))}px`
    root.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true })
  }, [menu])
  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(null)
    const outside = (event: PointerEvent) => {
      if (!menuElement.current?.contains(event.target as Node)) close()
    }
    window.addEventListener('pointerdown', outside, true)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('pointerdown', outside, true)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [menu])

  function closeMenu(refocus = false) {
    setMenu(null)
    if (refocus) menu?.origin.focus({ preventScroll: true })
  }

  function toggle(id: string) {
    setExpanded(previous => {
      const next = new Set(previous)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function select(row: Row) {
    props.onSelect(row.node.id)
    if (row.node.page == null && row.hasChildren) toggle(row.node.id)
  }

  function commit(edit: PdfOutlineEdit) {
    if (!canMutate || pending.current) return false
    const next = editPdfOutline(entries, edit)
    if (!next) return false
    if (next.some(entry => entry.level > 20)) {
      setValidation('目录层级最多 21 层')
      return false
    }
    setValidation('')
    pending.current = true
    void props.onSave(next).finally(() => { pending.current = false })
    return true
  }

  function beginRename(node: OutlineNode) {
    window.clearTimeout(clickTimer.current)
    editingId.current = node.id
    setEditing(node.id)
    setDraft(node.title)
  }

  function finishRename(save: boolean) {
    const id = editingId.current
    editingId.current = null
    setEditing(null)
    if (save && id && draft.trim()) commit({ kind: 'rename', id, title: draft.trim() })
  }

  function openMenu(origin: HTMLElement, nodeId: string | null, x?: number, y?: number) {
    window.clearTimeout(clickTimer.current)
    const bounds = origin.getBoundingClientRect()
    setMenu({ origin, nodeId, x: x || bounds.right - 8, y: y || bounds.bottom + 2 })
  }

  function rowKey(event: KeyboardEvent<HTMLDivElement>, row: Row) {
    if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) {
      event.preventDefault()
      openMenu(event.currentTarget, row.node.id)
      return
    }
    if (event.altKey && canEdit && event.key.startsWith('Arrow')) {
      event.preventDefault()
      const direction = event.key.slice(5).toLowerCase() as 'up' | 'down' | 'left' | 'right'
      commit({ kind: 'step', id: row.node.id, direction })
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const siblings = Array.from(tree.current?.querySelectorAll<HTMLElement>('.outline-row') ?? [])
      siblings[siblings.indexOf(event.currentTarget) + (event.key === 'ArrowUp' ? -1 : 1)]?.focus()
    } else if (row.hasChildren && ((event.key === 'ArrowRight' && !row.expanded) || (event.key === 'ArrowLeft' && row.expanded))) {
      event.preventDefault()
      toggle(row.node.id)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      select(row)
    }
  }

  function menuKey(event: KeyboardEvent<HTMLDivElement>) {
    event.stopPropagation()
    if (event.key === 'Escape') { event.preventDefault(); closeMenu(true); return }
    if (event.key === 'Tab') { closeMenu(); return }
    if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button[role^="menuitem"]:not(:disabled)'))
    if (!buttons.length) return
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
      : (index + (event.key === 'ArrowUp' ? -1 : 1) + buttons.length) % buttons.length
    buttons[next]?.focus()
  }

  const page = Math.min(Math.max(1, Math.floor(currentPage || 1)), Math.max(pageCount || 1, 1))
  function openAdd() { setTitle(''); setValidation(''); setDialog({ kind: 'add', page }) }
  const node = menu?.nodeId ? nodes.get(menu.nodeId) : undefined
  const add: Action = { key: 'add-current', label: '添加当前页', disabled: !canMutate, run: openAdd }
  const actions: Action[] = node ? [
    { key: 'search', label: '搜索该节', run: () => props.onSearch(node.id) },
    ...(canEdit ? [add,
      { key: 'rename', label: '重命名', disabled: !canMutate, run: () => beginRename(node) },
      { key: 'set-current', label: '设为当前页', disabled: !canMutate, run: () => { commit({ kind: 'page', id: node.id, page }) } },
      { key: 'delete', label: '删除', disabled: !canMutate, run: () => setDialog({ kind: 'delete', node }) },
    ] : []),
  ] : [
    { key: 'expand-all', label: '全部展开', disabled: !branchIds.length, run: () => setExpanded(new Set(branchIds)) },
    { key: 'collapse-all', label: '全部折叠', disabled: !expanded.size, run: () => setExpanded(new Set()) },
    ...(canEdit ? [add] : []),
  ]
  const closeDialog = () => { setDialog(null); setValidation('') }

  function dragTarget(target: OutlineNode) {
    const source = dragId.current && nodes.get(dragId.current)
    return canMutate && source && !containsPdfOutlineNode(source, target) ? source : undefined
  }

  function endDrag() { dragId.current = null; setDragging(null); setDrop(null) }

  return <div ref={panel} className={`pdf-outline-panel${showNumbers ? '' : ' hide-page-numbers'}`} onKeyDown={event => event.stopPropagation()}
    onContextMenu={event => { event.stopPropagation(); event.preventDefault(); openMenu(event.currentTarget, null, event.clientX, event.clientY) }}>
    {error && <div className="outline-error" role="alert"><span className="outline-error-text">{error}</span>
      <button type="button" className="outline-action" onClick={props.onReload}>重新加载</button></div>}
    {validation && !dialog && <p className="outline-error" role="alert">{validation}</p>}
    {!entries.length ? <div className="outline-empty">{busy ? '目录加载中' : '暂无目录'}</div>
      : <div ref={tree} className="outline-list" role="tree" aria-label="PDF 目录"><div ref={overflowContent}>
        {rows.map(row => {
          const { node: item, depth, hasChildren, expanded: open } = row
          return <div key={item.id} className={['outline-row', item === visibleActive && split !== 1 && 'is-active',
            dragging === item.id && 'is-dragging', drop?.id === item.id && `is-drop-${drop.position}`].filter(Boolean).join(' ')}
            role="treeitem" aria-level={depth + 1} aria-expanded={hasChildren ? open : undefined}
            aria-selected={item === visibleActive && split !== 1} tabIndex={0} draggable={canMutate && !editing}
            style={{ paddingLeft: `calc(${depth} * var(--reader-tree-indent, 12px))` }} onKeyDown={event => rowKey(event, row)}
            onClick={() => { window.clearTimeout(clickTimer.current); clickTimer.current = window.setTimeout(() => select(row), 250) }}
            onDoubleClick={() => { window.clearTimeout(clickTimer.current); if (hasChildren) toggle(item.id) }}
            onContextMenu={event => { event.stopPropagation(); event.preventDefault(); openMenu(event.currentTarget, item.id, event.clientX, event.clientY) }}
            onDragStart={event => {
              if (!canMutate || editing) { event.preventDefault(); return }
              window.clearTimeout(clickTimer.current)
              dragId.current = item.id
              setDragging(item.id)
              event.dataTransfer.setData('text/plain', item.id)
              event.dataTransfer.effectAllowed = 'move'
            }} onDragOver={event => {
              if (!dragTarget(item)) { setDrop(null); return }
              event.preventDefault()
              event.dataTransfer.dropEffect = 'move'
              setDrop({ id: item.id, position: dropPosition(event), x: event.clientX + 14, y: event.clientY + 16, title: item.title })
            }} onDragLeave={event => {
              if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDrop(null)
            }} onDrop={event => {
              event.preventDefault()
              const source = dragTarget(item)
              if (source) commit({ kind: 'move', id: source.id, targetId: item.id, position: dropPosition(event) })
              endDrag()
            }} onDragEnd={endDrag}>
            {hasChildren ? <button type="button" className="outline-toggle" aria-label={open ? '折叠' : '展开'}
              onClick={event => { event.stopPropagation(); toggle(item.id) }} onDoubleClick={event => event.stopPropagation()}>
              <svg className={`outline-caret${open ? ' is-open' : ''}`} viewBox="0 0 16 16" aria-hidden="true">
                <path d="M6 4 L10 8 L6 12" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button> : <span className="outline-toggle-placeholder" aria-hidden="true" />}
            {editing === item.id ? <input ref={renameInput} className="outline-title-input" aria-label="目录标题" maxLength={300}
              value={draft} onChange={event => setDraft(event.currentTarget.value)} onBlur={() => finishRename(true)}
              onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()} onKeyDown={event => {
                event.stopPropagation()
                if (event.key === 'Enter' && !event.nativeEvent.isComposing) finishRename(true)
                if (event.key === 'Escape') finishRename(false)
              }} /> : <span className="outline-title" title={item.title}>{item.title}</span>}
            {showNumbers && item.page != null && <span className="outline-page">{item.page}</span>}
          </div>
        })}
      </div></div>}
    {menu && createPortal(<div ref={menuElement} className={`outline-context-menu library-reader-theme-dialog ${themeClass}`}
      role="menu" aria-label="目录操作" onKeyDown={menuKey} onContextMenu={event => { event.stopPropagation(); event.preventDefault() }}>
      {actions.map(action => <button key={action.key} type="button" role="menuitem" disabled={action.disabled}
        className={`outline-context-item${action.key === 'delete' ? ' is-danger' : ''}`}
        onClick={() => { closeMenu(); action.run() }}>{action.label}</button>)}
      <button type="button" role="menuitemcheckbox" aria-checked={showNumbers} className="outline-context-item"
        onClick={() => { setShowNumbers(!showNumbers); try { localStorage.setItem(PAGE_NUMBERS, String(!showNumbers)) } catch { /* Session only. */ } closeMenu(true) }}>
        显示页码{showNumbers && <span className="menu-check" aria-hidden="true">✓</span>}
      </button>
      <ReaderOutlineLevelOptions level={outlineLevel} onSelect={level => { props.onLevel(level); closeMenu(true) }} />
    </div>, document.body)}
    {drop && createPortal(<div className="outline-drop-hint" style={{ left: drop.x, top: drop.y }}>
      {drop.position === 'inside' ? `作为「${drop.title}」的子级` : `插入到「${drop.title}」${drop.position === 'before' ? '之前' : '之后'}`}
    </div>, document.body)}
    {dialog && createPortal(<BookshelfDialog title={dialog.kind === 'add' ? '添加目录' : '删除目录'} width={420} error={validation}
      onClose={closeDialog} actions={<><button type="button" onClick={closeDialog}>取消</button>
        <button type="submit" form={formId} disabled={!canMutate} className="primary">{dialog.kind === 'add' ? '添加' : '删除'}</button></>}>
      <form id={formId} className="bookshelf-dialog-form" onSubmit={event => {
        event.preventDefault()
        if (dialog.kind === 'add' && !title.trim()) { setValidation('请输入 1–300 字的标题'); return }
        const edit: PdfOutlineEdit = dialog.kind === 'add'
          ? { kind: 'add', entry: { id: globalThis.crypto.randomUUID?.() ?? String(Date.now()), title: title.trim(), page: dialog.page, level: 0 } }
          : { kind: 'delete', id: dialog.node.id }
        if (commit(edit)) closeDialog()
      }}>
        {dialog.kind === 'add' ? <label>链接到第 {dialog.page} 页<input aria-label="目录标题" maxLength={300} value={title}
          onChange={event => setTitle(event.currentTarget.value)} /></label>
          : <p>确定删除「{dialog.node.title}」{dialog.node.children.length > 0 && `及其 ${pdfOutlineDescendants(dialog.node)} 个子项`}？</p>}
      </form>
    </BookshelfDialog>, document.body)}
  </div>
}
