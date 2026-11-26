import React, { useEffect, useRef, type CSSProperties } from 'react'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { bookshelfLayoutKey, type BookshelfDropTarget } from './bookshelfLayout'
import type { BookshelfBook, createBookshelfLayoutSession } from './bookshelfLayoutSession'
import { useBookshelfBookDrag } from './useBookshelfBookDrag'
import { useBookshelfWall, type BookshelfWallModel, type WallSiteCard } from './useBookshelfWall'
import './bookshelfGallery.css'

type GalleryStyle = CSSProperties & { [variable: `--${string}`]: string | number | undefined }

interface CanvasItem {
  key: string
  className: string
  style: GalleryStyle
  tooltip: string
  onClick: (event: MouseEvent) => void
  onContext: (event: MouseEvent) => void
}

interface FolderCard extends CanvasItem {
  kind: 'folder'
  id: string
  name: string
  count: number
}

interface BookCard extends CanvasItem {
  kind: 'book'
  pdfId?: number
  dragBook?: BookshelfBook
  title: Array<{ text: string; combined?: boolean; compact?: boolean }>
  tone?: string
  qualifier?: string
  author?: string
  year?: string
  bookmarked: boolean
}

export type GalleryItemModel = FolderCard | BookCard

interface BookshelfRow {
  index: number
  groups: Array<{
    key: string
    layoutKey?: string
    position: number
    stacked: boolean
    items: GalleryItemModel[]
  }>
}
export interface BookshelfGalleryModel {
  rows: BookshelfRow[]
  style: GalleryStyle
  shelf: string
  dragEnabled: boolean
  onDragNearEdge: (event: PointerEvent) => void
  onScroll: (scroller: HTMLElement, dragging: boolean) => void
  wall?: BookshelfWallModel
  onRowContext: (event: MouseEvent, shelf: number, row: HTMLElement) => void
}

export function BookshelfGallery({ model, sites, layout, setScroller, pendingDrop, importingDrag = false }: {
  model: BookshelfGalleryModel
  sites: WallSiteCard[]
  layout: ReturnType<typeof createBookshelfLayoutSession>
  setScroller: (element: HTMLElement | null) => void
  pendingDrop?: BookshelfDropTarget | null
  importingDrag?: boolean
}) {
  const surface = useRef<HTMLDivElement | null>(null)
  const { drag, start, suppressClick } = useBookshelfBookDrag({
    surface, shelf: model.shelf, enabled: model.dragEnabled, layout, nearEdge: model.onDragNearEdge,
  })
  const wall = useBookshelfWall(surface, model.wall, model.dragEnabled && !!model.wall, model.onDragNearEdge)
  const bindScroller = React.useCallback((element: HTMLDivElement | null) => {
    surface.current = element
    setScroller(element)
  }, [setScroller])
  useEffect(() => {
    if (surface.current) return registerContextMenuSurface(surface.current, { selector: '.bookshelf-row' })
  }, [])

  return <div ref={bindScroller} className="bookshelf-scroll"
    onScroll={event => model.onScroll(event.currentTarget, importingDrag || drag !== null || wall.preview !== null)}
    onClickCapture={event => {
      if (suppressClick.current && event.detail > 0) {
        event.preventDefault()
        event.stopPropagation()
      }
    }}>
    <div className="bookshelf-grid" style={model.style}>
      {model.rows.map(row => {
        const drop = drag?.drop?.shelfIndex === row.index ? drag.drop : null
        const fileDrop = pendingDrop?.shelfIndex === row.index ? pendingDrop : null
        const highlighted = fileDrop || (drop && !drop.overPdf)
        return <div key={row.index} className={highlighted ? 'bookshelf-row drag-target' : 'bookshelf-row'}
          data-shelf-index={row.index} onPointerDown={event => wall.startSelection(event.nativeEvent, row.index, event.currentTarget)}
          onContextMenu={event => {
            event.preventDefault()
            model.onRowContext(event.nativeEvent, row.index, event.currentTarget)
          }}>
          {row.groups.map(group => {
            const insertBefore = group.layoutKey && (drop?.before === group.layoutKey || fileDrop?.before === group.layoutKey)
            const insertBeforeStackedPdf = drop?.overPdf && group.stacked && group.items.some(item => (
              item.kind === 'book' && 'pdf:' + item.pdfId === drop.before
            ))
            return <div key={group.key} className={['book-group', group.stacked && 'horizontal-book-stack',
              (insertBefore || insertBeforeStackedPdf) && 'insert-before'].filter(Boolean).join(' ')}
              data-group-key={group.key} data-layout-key={group.layoutKey} data-position-index={group.position}>
              {group.items.map(item => {
                const book = item.kind === 'book' ? item.dragBook : undefined
                const layoutKey = book && bookshelfLayoutKey({
                  resource_type: book.kind === 'pdf' ? 'pdf' : 'book_asset', resource_id: String(book.id),
                })
                return <GalleryItem key={item.key} item={item} offset={drag?.key === layoutKey ? drag : null}
                  onPointerDown={book && layoutKey ? event => start(event, { ...book, layoutKey, groupKey: group.key }) : undefined} />
              })}
            </div>
          })}
          {drop && drop.before == null && <span className="book-drop-end-marker" aria-hidden="true" />}
          {model.wall && <BookshelfWall row={row.index} wall={wall}
            sites={sites.filter(site => (wall.positions?.[site.id]?.shelfIndex ?? 0) === row.index)} />}
        </div>
      })}
    </div>
  </div>
}

function GalleryItem({ item, offset, onPointerDown }: {
  item: GalleryItemModel
  offset?: { x: number; y: number } | null
  onPointerDown?: (event: PointerEvent) => void
}) {
  const context = (event: React.MouseEvent) => {
    event.preventDefault()
    event.stopPropagation()
    item.onContext(event.nativeEvent)
  }
  if (item.kind === 'folder') {
    return <button type="button" className={item.className} data-folder-id={item.id}
      style={item.style} title={item.tooltip} onClick={event => item.onClick(event.nativeEvent)} onContextMenu={context}>
      <span>{item.name}</span><small>{item.count}</small>
    </button>
  }
  const style: GalleryStyle = offset ? { ...item.style, '--book-drag-x': offset.x + 'px', '--book-drag-y': offset.y + 'px' } : item.style
  return <button type="button" className={offset ? item.className + ' dragging' : item.className} data-pdf-id={item.pdfId} draggable={false}
    style={style} title={item.tooltip} onPointerDown={onPointerDown && (event => onPointerDown(event.nativeEvent))}
    onClick={event => item.onClick(event.nativeEvent)} onContextMenu={context}>
    {item.bookmarked && <span className="book-progress-bookmark" aria-hidden="true" />}
    <span className={item.tone ? `book-spine ${item.tone}` : 'book-spine'}>
      <span className="book-spine-title">{item.title.map((segment, index) =>
        <span key={index} className={['book-spine-title-token', segment.combined && 'is-combined',
          /^[:：]$/.test(segment.text) && 'is-vertical-colon', segment.compact && 'is-compact-vertical-token'].filter(Boolean).join(' ')}>
          {segment.text}
        </span>)}</span>
      {item.qualifier && <span className="book-spine-qualifier">{item.qualifier}</span>}
      {item.author && <span className="book-spine-author">{item.author}</span>}
      {item.year && <span className="book-spine-start-year">{item.year}</span>}
    </span>
  </button>
}

function BookshelfWall({ row, wall, sites }: {
  row: number
  wall: ReturnType<typeof useBookshelfWall>
  sites: WallSiteCard[]
}) {
  const selection = wall.selection?.row === row ? wall.selection : null
  return <nav className="bookshelf-wall-sites" aria-label="常用网站" data-wall-shelf-index={row}
    aria-hidden={sites.length === 0} onContextMenu={event => event.stopPropagation()}>
    {wall.marquee?.row === row && <span className="wall-site-selection-marquee" style={wall.marquee.style} aria-hidden="true" />}
    {sites.map(site => {
      const position = wall.positions?.[site.id]
      const style: GalleryStyle = { '--wall-site-logo-size': site.logoSize + 'px' }
      if (position) Object.assign(style, {
        position: 'absolute', left: position.xRatio * 100 + '%', top: position.yRatio * 100 + '%',
        transform: 'translate(-50%, -50%)',
      })
      return <a key={site.id}
        className={['bookshelf-wall-site', wall.preview?.id === site.id && 'dragging',
          selection?.ids.includes(site.id) && 'selected'].filter(Boolean).join(' ')}
        href={site.url} target="_blank" rel="noopener noreferrer" data-wall-site-id={site.id}
        title={site.tooltip} style={style} draggable={false} onDragStart={event => event.preventDefault()}
        onPointerDown={event => wall.startSite(event.nativeEvent, event.currentTarget, site.id)}
        onClick={event => {
          if (wall.suppressed.current === site.id) {
            event.preventDefault()
            event.stopPropagation()
          }
        }}
        onContextMenu={event => {
          event.preventDefault()
          event.stopPropagation()
          wall.clearSelection()
          site.onContext()
        }}>
        <span className="bookshelf-wall-site-icon">
          {site.icon ? <img src={site.icon} alt="" draggable={false} loading="lazy"
            onDragStart={event => event.preventDefault()} onError={site.onIconError} /> : <span>{site.fallback}</span>}
        </span>
        {site.title.trim() && <span className="bookshelf-wall-site-title">{site.title}</span>}
      </a>
    })}
    {selection?.toolbar && <div className="wall-site-selection-toolbar" style={selection.toolbar} role="toolbar" aria-label="Logo 排版">
      <button type="button" title="自动对齐并等距排列"
        onClick={event => { event.stopPropagation(); wall.align() }}>整理</button>
    </div>}
  </nav>
}
