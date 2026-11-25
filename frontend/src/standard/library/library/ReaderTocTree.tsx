import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { readerTreeAncestors, readerTreeRows, type ReaderTreeItem } from './readerTree'
import { ReaderTreeSplitMenu, type ReaderTreeMenuPosition, type ReaderTreeOutline } from './ReaderTreeSplitMenu'
import './readerNavigation.css'

interface Props {
  items: ReaderTreeItem[]
  activeId: string
  storageKey: string
  expandAll?: boolean
  defaultExpandDepth?: number
  label?: string
  outline?: ReaderTreeOutline
  onSelect: (id: string) => void
}

const noCollapsedBranches = new Set<string>()

function savedBranches(key: string): Set<string> | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) || 'null')
    return Array.isArray(value) ? new Set(value.filter((id): id is string => typeof id === 'string')) : null
  } catch { return null }
}

export function ReaderTocTree(props: Props) {
  return <ReaderTocTreeContent key={props.storageKey} {...props} />
}

function ReaderTocTreeContent({ items, activeId, storageKey, expandAll, defaultExpandDepth, label, outline, onSelect }: Props) {
  const [saved, setSaved] = useState(() => savedBranches(storageKey))
  const [menuPosition, setMenuPosition] = useState<ReaderTreeMenuPosition | null>(null)
  const navigation = useRef<HTMLElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const revealActive = useRef(false)
  const defaults = useMemo(() => defaultExpandDepth === undefined ? noCollapsedBranches : new Set(
    readerTreeRows(items, noCollapsedBranches).filter(row => row.hasChildren && row.depth >= defaultExpandDepth).map(row => row.id),
  ), [items, defaultExpandDepth])
  const collapsed = saved ?? defaults
  const rows = useMemo(() => readerTreeRows(items, expandAll ? noCollapsedBranches : collapsed), [items, expandAll, collapsed])
  const hasBranches = rows.some(item => item.hasChildren)
  const menuEnabled = outline !== undefined
  const closeMenu = useCallback(() => setMenuPosition(null), [])

  useLayoutEffect(() => {
    revealActive.current = Boolean(activeId)
    if (!activeId) return
    const ancestors = readerTreeAncestors(items, activeId)
    setSaved(previous => {
      const current = previous ?? defaults
      if (!ancestors.some(parent => current.has(parent))) return previous
      const next = new Set(current)
      for (const parent of ancestors) next.delete(parent)
      return next
    })
  }, [activeId, items, defaults])
  useLayoutEffect(() => {
    if (!revealActive.current) return
    const active = navigation.current?.querySelector('[aria-current="location"]')
    if (!active) return
    active.scrollIntoView?.({ block: 'nearest' })
    revealActive.current = false
  }, [activeId, rows])

  useLayoutEffect(() => {
    const scroller = navigation.current
    const inner = content.current
    if (!scroller || !inner) return
    function measure() {
      if (!scroller || !inner) return
      scroller.toggleAttribute('data-overflow', inner.offsetHeight > scroller.clientHeight)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(scroller)
    observer.observe(inner)
    return () => observer.disconnect()
  }, [])
  useEffect(() => {
    const element = navigation.current
    if (menuEnabled && element) return registerContextMenuSurface(element)
    closeMenu()
  }, [menuEnabled, closeMenu])

  function toggle(id: string) {
    const next = new Set(collapsed)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setSaved(next)
    try { localStorage.setItem(storageKey, JSON.stringify([...next])) } catch { /* Session-only preference. */ }
  }

  return <>
    <nav ref={navigation} className="reader-tree" aria-label={label || '全书目录'}
      onContextMenu={outline && (event => {
        if (event.defaultPrevented) return
        event.preventDefault()
        event.stopPropagation()
        const origin = (event.target as Element).closest('button') ?? event.currentTarget
        setMenuPosition({ x: event.clientX, y: event.clientY, origin })
      })}
      onKeyDown={outline && (event => {
        if (event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) return
        event.preventDefault()
        event.stopPropagation()
        const origin = (event.target as Element).closest('button') ?? event.currentTarget
        const { left, bottom } = origin.getBoundingClientRect()
        setMenuPosition({ x: left, y: bottom, origin })
      })}>
      <div ref={content}>
        {rows.map(item => {
          const expanded = expandAll || !collapsed.has(item.id)
          const active = item.id === activeId
          return <div key={item.id} className={`reader-tree-row${active ? ' active' : ''}`}
            style={{ paddingLeft: `calc(${item.depth} * var(--reader-tree-indent, 12px))` }}>
            {item.hasChildren
              ? <button type="button" className="reader-tree-toggle" aria-expanded={expanded}
                aria-label={`${collapsed.has(item.id) ? '展开' : '收起'}${item.title}`} onClick={() => toggle(item.id)}>
                <svg className="reader-tree-chevron" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
                  <path d="m4.5 6.25 3.5 3.5 3.5-3.5" transform={expanded ? undefined : 'rotate(-90 8 8)'} />
                </svg>
              </button>
              : hasBranches && <span className="reader-tree-toggle" />}
            <button type="button" className="reader-tree-target" title={item.title}
              aria-current={active ? 'location' : undefined} onClick={() => onSelect(item.id)}>
              {item.number && <span className="reader-tree-number">{item.number}</span>}{item.title}
            </button>
          </div>
        })}
      </div>
    </nav>
    {outline && menuPosition && <ReaderTreeSplitMenu position={menuPosition} outline={outline} onClose={closeMenu} />}
  </>
}
