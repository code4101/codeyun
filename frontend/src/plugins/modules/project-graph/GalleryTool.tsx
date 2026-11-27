import React, { useLayoutEffect, useRef, useState, type DragEvent, type FormEvent, type KeyboardEvent } from 'react'
import { foldNewGroups, renameCommand, type GalleryCanvasDrag, type GalleryCommand, type GalleryGroup, type GalleryPreview, type GallerySnapshot } from './gallery'

type ItemDrag = { documentId: string; itemId: string } | null
type Edit = { kind: 'group' | 'item'; id: string; title: string; original: string }
const GROUP_DRAG = 'application/x-codeyun-gallery-group'
const ITEM_DRAG = 'application/x-codeyun-gallery-item'

export interface GalleryControls {
  scope: string
  searchOpen: boolean
  creating: boolean
  locked: boolean
  toggleSearch: () => void
  toggleCreate: () => void
  canvasDrag: (value: GalleryCanvasDrag) => string | undefined
}

export interface GalleryToolProps {
  state: GallerySnapshot | null
  scope: string
  disabled: boolean
  onCommand: (command: GalleryCommand) => void
  onItemDrag: (drag: ItemDrag) => void
  onControls: (controls: GalleryControls | null) => void
}

/** The canvas sends viewport coordinates. Native drag payloads handle moves within the gallery. */
export function GalleryTool(props: GalleryToolProps) {
  return <ScopedGallery key={props.scope} {...props} />
}

function ScopedGallery({ state, scope, disabled, onCommand, onItemDrag, onControls }: GalleryToolProps) {
  const root = useRef<HTMLElement>(null)
  const storedAt = useRef(-Infinity)
  const renaming = useRef<Edit | null>(null)
  const [editing, setEditing] = useState<Edit | null>(null)
  const [groups, setGroups] = useState(() => ({ seen: new Set<string>(), collapsed: new Set<string>() }))
  const [searchOpen, setSearchOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [creating, setCreating] = useState(false)
  const [newGroup, setNewGroup] = useState('')
  const [over, setOver] = useState('')
  const [notice, setNotice] = useState<Record<string, string>>({})
  const locked = disabled || !state || state.readOnly
  const selected = locked ? 0 : state.selection.ids.length
  const search = query.trim().toLocaleLowerCase()

  useLayoutEffect(() => {
    if (!state?.groups.some(group => !groups.seen.has(group.id))) return
    setGroups(previous => {
      const next = { seen: new Set(previous.seen), collapsed: new Set(previous.collapsed) }
      foldNewGroups(next.collapsed, next.seen, state.groups)
      return next
    })
  }, [state?.groups, groups.seen])

  function changeEdit(edit: Edit | null) {
    renaming.current = edit
    setEditing(edit)
  }

  useLayoutEffect(() => {
    if (locked) {
      changeEdit(null)
      setCreating(false)
    }
  }, [locked])

  function collapse(groupId: string, folded: boolean) {
    setGroups(previous => {
      const collapsed = new Set(previous.collapsed)
      if (folded) collapsed.add(groupId)
      else collapsed.delete(groupId)
      return { ...previous, collapsed }
    })
  }

  function toggle(groupId: string) { collapse(groupId, !groups.collapsed.has(groupId)) }

  function clickGroup(groupId: string) {
    if (Date.now() - storedAt.current < 500) return
    if (!selected) return toggle(groupId)
    storedAt.current = Date.now()
    onCommand({ action: 'store', groupId, selectedIds: state!.selection.ids })
  }

  function doubleClickGroup(group: GalleryGroup) {
    if (!locked && !selected && Date.now() - storedAt.current >= 500) {
      changeEdit({ kind: 'group', id: group.id, title: group.title, original: group.title })
    }
  }

  function removeGroup(groupId: string) {
    if (locked || renaming.current) return
    if (!state.items.some(item => item.groupId === groupId)) {
      onCommand({ action: 'delete-group', groupId })
      return
    }
    setNotice(previous => ({ ...previous, [groupId]: '先移走子图' }))
    setTimeout(() => setNotice(previous => {
      const { [groupId]: _, ...rest } = previous
      return rest
    }), 1600)
  }

  function canvasDrag(value: GalleryCanvasDrag) {
    setOver('')
    if (locked || value.phase === 'cancel' || !root.current) return
    const target = root.current.ownerDocument.elementFromPoint(value.x, value.y)
    const tool = root.current.closest('[data-dock-tool="gallery"]')
    if (!target || !(root.current.contains(target) || tool?.contains(target))) return
    const id = target.closest<HTMLElement>('[data-gallery-group]')?.dataset.galleryGroup ?? state.groups[0]?.id
    const group = state.groups.find(item => item.id === id)
    if (!group) return
    if (value.phase === 'end') {
      if (value.ids.length) {
        onCommand({ action: 'store', groupId: group.id, selectedIds: value.ids })
        collapse(group.id, false)
      }
    } else setOver(group.id)
    return group.title
  }

  useLayoutEffect(() => {
    onControls({
      scope, locked, searchOpen, creating, canvasDrag,
      toggleSearch() {
        setSearchOpen(!searchOpen)
        if (searchOpen) setQuery('')
      },
      toggleCreate() {
        if (locked) return
        setCreating(!creating)
        setNewGroup('')
      },
    })
  })
  useLayoutEffect(() => () => onControls(null), [onControls])

  function create(event: FormEvent) {
    event.preventDefault()
    const title = newGroup.trim()
    if (locked || !title) return
    onCommand({ action: 'create-group', title })
    setNewGroup('')
    setCreating(false)
  }

  /** Enter and blur can share a native event batch. Clear the edit synchronously before either commits. */
  function rename() {
    const edit = renaming.current
    if (!edit) return
    changeEdit(null)
    const command = locked ? null : renameCommand(edit)
    if (command) onCommand(command)
  }

  function nameKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      changeEdit(null)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      rename()
    }
  }

  function drag(event: DragEvent, kind: 'group' | 'item', id: string) {
    if (kind === 'item') event.stopPropagation()
    if (locked) { event.preventDefault(); return }
    event.dataTransfer.effectAllowed = 'move'
    if (kind === 'group') {
      event.dataTransfer.setData(GROUP_DRAG, JSON.stringify({ scope, groupId: id }))
    } else {
      const payload = { documentId: scope, itemId: id }
      event.dataTransfer.setData(ITEM_DRAG, JSON.stringify(payload))
      onItemDrag(payload)
    }
  }

  function dragOver(event: DragEvent, groupId: string) {
    if (locked || !event.dataTransfer.types.some(type => type === ITEM_DRAG || type === GROUP_DRAG)) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
    setOver(groupId)
  }

  function drop(event: DragEvent, groupId: string) {
    setOver('')
    if (locked) return
    event.preventDefault()
    try {
      const moved = event.dataTransfer.getData(GROUP_DRAG)
      if (moved) {
        const value = JSON.parse(moved)
        if (value.scope === scope && typeof value.groupId === 'string' && value.groupId !== groupId) {
          onCommand({ action: 'place-group', groupId: value.groupId, beforeId: groupId })
        }
        return
      }
      const raw = event.dataTransfer.getData(ITEM_DRAG)
      if (!raw) return
      const value = JSON.parse(raw)
      if (value.documentId === scope && typeof value.itemId === 'string') {
        onCommand({ action: 'move', itemId: value.itemId, groupId })
        collapse(groupId, false)
      }
    } catch { /* Ignore foreign drag payloads. */ }
  }

  function nameInput(edit: Edit) {
    const group = edit.kind === 'group'
    return <input className="inline-name" value={edit.title} autoFocus maxLength={120}
      aria-label={group ? '分组名称' : '子图名称'} draggable={false}
      onChange={event => changeEdit({ ...edit, title: event.currentTarget.value })}
      onKeyDown={nameKeyDown} onBlur={rename}
      onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()} />
  }

  return <section ref={root} className="gallery-tool" aria-label="图库内容" onKeyDown={event => {
    if (event.key !== 'Escape') return
    changeEdit(null)
    setCreating(false)
  }}>
    {searchOpen && <div className="search">
      <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6" /><path d="m15 15 5 5" /></svg>
      <input value={query} autoFocus type="search" placeholder="搜索子图" aria-label="搜索图库子图"
        onChange={event => setQuery(event.currentTarget.value)} />
    </div>}
    {creating && <form className="inline-form" onSubmit={create}>
      <input value={newGroup} autoFocus maxLength={120} placeholder="分组名称" aria-label="新分组名称" disabled={locked}
        onChange={event => setNewGroup(event.currentTarget.value)} />
      <button disabled={locked || !newGroup.trim()} aria-label="添加分组">✓</button>
      <button type="button" aria-label="取消添加分组" onClick={() => setCreating(false)}>×</button>
    </form>}
    {!state && <p className="empty">{scope ? '正在加载…' : '打开画布后查看图库'}</p>}
    {state?.readOnly && <p className="readonly">只读</p>}
    <div className="groups">
      {state?.groups.map(group => {
        const groupItems = state.items.filter(item => item.groupId === group.id)
        const items = groupItems.filter(item => item.title.toLocaleLowerCase().includes(search))
        const expanded = !!search || !groups.collapsed.has(group.id)
        const groupEdit = editing?.kind === 'group' && editing.id === group.id ? editing : null
        return <section key={group.id} className={over === group.id ? 'group over' : 'group'} data-gallery-group={group.id}
          onDragOver={event => dragOver(event, group.id)} onDrop={event => drop(event, group.id)}
          onDragLeave={event => {
            const target = event.relatedTarget
            if (!(target instanceof Node && event.currentTarget.contains(target))) setOver('')
          }}>
          <div className={selected && !groupEdit ? 'group-heading storing' : 'group-heading'}
            draggable={!locked && !groupEdit} onDragStart={event => drag(event, 'group', group.id)}>
            <button className="fold" aria-label={`${expanded ? '折叠' : '展开'}${group.title}`} aria-expanded={expanded}
              onClick={() => toggle(group.id)}>
              <svg viewBox="0 0 16 16" className={expanded ? 'chevron expanded' : 'chevron'}><path d="m6 4 4 4-4 4" /></svg>
            </button>
            {groupEdit ? <div className="group-title">{nameInput(groupEdit)}</div>
              : <button className="group-title" aria-label={selected ? `收纳选中到${group.title}` : undefined}
                aria-expanded={selected ? undefined : expanded} title={notice[group.id] || undefined}
                onClick={() => clickGroup(group.id)} onDoubleClick={() => doubleClickGroup(group)}
                onKeyDown={event => {
                  if (event.key !== 'Delete' && event.key !== 'Backspace') return
                  event.preventDefault()
                  removeGroup(group.id)
                }}>
                <span>{group.title}</span>
                {notice[group.id] && <small className="notice" role="status">{notice[group.id]}</small>}
                {!!selected && <small className="store-hint" aria-hidden="true">+{selected}</small>}
                <small className="count">{groupItems.length}</small>
              </button>}
          </div>
          {expanded && items.map(item => <article key={item.id} className="item" data-gallery-item={item.id}
            draggable={!locked && !(editing?.kind === 'item' && editing.id === item.id)}
            onDragStart={event => drag(event, 'item', item.id)} onDragEnd={() => onItemDrag(null)}>
            <div className="item-row">
              <div className="thumbnail" aria-hidden="true"><GalleryThumbnail preview={item.preview} /></div>
              <div className="item-copy">
                {editing?.kind === 'item' && editing.id === item.id ? nameInput(editing)
                  : <div className="item-title" title={item.title} onDoubleClick={() => {
                    if (!locked) changeEdit({ kind: 'item', id: item.id, title: item.title, original: item.title })
                  }}>{item.title}</div>}
              </div>
              {!locked && <div className="item-actions hover-action">
                <button className="icon take" aria-label={`取回画布：${item.title}`} title="取回画布"
                  onClick={() => onCommand({ action: 'take', itemId: item.id })}>
                  <svg viewBox="0 0 24 24"><path d="m8 5-4 4 4 4M4 9h10a5 5 0 0 1 0 10h-3" /></svg>
                </button>
              </div>}
            </div>
          </article>)}
          {expanded && search && !items.length && <p className="empty search-empty">没有匹配的子图</p>}
        </section>
      })}
      {state && !state.groups.length && <p className="empty">点击 + 添加分组</p>}
    </div>
  </section>
}

function GalleryThumbnail({ preview }: { preview?: GalleryPreview }) {
  if (!preview?.nodes.length) return <svg viewBox="0 0 24 24" className="fallback">
    <rect x="4" y="4" width="16" height="16" rx="3" /><path d="M8 9h8M8 13h5" />
  </svg>
  const byId = new Map(preview.nodes.map(node => [node.id, node]))
  return <svg viewBox="0 0 96 62">
    {preview.edges.map((edge, index) => {
      const source = byId.get(edge.source), target = byId.get(edge.target)
      if (!source || !target) return null
      const x = source.x + source.width / 2, y = source.y + source.height / 2
      const tx = target.x + target.width / 2, ty = target.y + target.height / 2
      return <path key={index} d={`M${x},${y} H${(x + tx) / 2} V${ty} H${tx}`} className="preview-edge" />
    })}
    {preview.nodes.map(node => <rect key={node.id} x={node.x} y={node.y} width={node.width} height={node.height} rx="1.5" className="preview-node" />)}
  </svg>
}
