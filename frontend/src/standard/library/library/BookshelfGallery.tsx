import React, { useEffect, useRef, type CSSProperties } from 'react'
import { registerContextMenuSurface } from '@/utils/contextMenu'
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
  title: Array<{ text: string; combined?: boolean; compact?: boolean }>
  tone?: string
  qualifier?: string
  author?: string
  year?: string
  bookmarked: boolean
  onPointerDown: (event: PointerEvent) => void
}

export type GalleryItemModel = FolderCard | BookCard

interface WallSiteCard {
  id: string
  title: string
  url: string
  tooltip?: string
  icon?: string
  fallback: string
  style: GalleryStyle
  dragging: boolean
  selected: boolean
  onClick: (event: MouseEvent) => void
  onPointerDown: (event: PointerEvent) => void
  onContext: (event: MouseEvent) => void
  onIconError: () => void
}
interface BookshelfRow {
  index: number
  groups: Array<{
    key: string
    position: number
    stacked: boolean
    insertBefore: boolean
    items: GalleryItemModel[]
  }>
  dragTarget: boolean
  dropEnd: boolean
  wall?: { sites: WallSiteCard[]; marquee?: CSSProperties; toolbar?: { style?: CSSProperties; align: () => void } }
}
export interface BookshelfGalleryModel {
  rows: BookshelfRow[]
  style: GalleryStyle
  onScroll: (scroller: HTMLElement) => void
  onRowPointerDown: (event: PointerEvent, shelf: number, row: HTMLElement) => void
  onRowContext: (event: MouseEvent, shelf: number, row: HTMLElement) => void
}

export function BookshelfGallery({ model, setScroller }: {
  model: BookshelfGalleryModel
  setScroller: (element: HTMLElement | null) => void
}) {
  const surface = useRef<HTMLDivElement | null>(null)
  const bindScroller = React.useCallback((element: HTMLDivElement | null) => {
    surface.current = element
    setScroller(element)
  }, [setScroller])
  useEffect(() => {
    if (surface.current) return registerContextMenuSurface(surface.current, { selector: '.bookshelf-row' })
  }, [])

  return <div ref={bindScroller} className="bookshelf-scroll" onScroll={event => model.onScroll(event.currentTarget)}>
    <div className="bookshelf-grid" style={model.style}>
      {model.rows.map(row => <div key={row.index} className={row.dragTarget ? 'bookshelf-row drag-target' : 'bookshelf-row'}
        data-shelf-index={row.index} onPointerDown={event => model.onRowPointerDown(event.nativeEvent, row.index, event.currentTarget)}
        onContextMenu={event => {
          event.preventDefault()
          model.onRowContext(event.nativeEvent, row.index, event.currentTarget)
        }}>
        {row.groups.map(group => <div key={group.key}
          className={['book-group', group.stacked && 'horizontal-book-stack', group.insertBefore && 'insert-before'].filter(Boolean).join(' ')}
          data-group-key={group.key} data-position-index={group.position}>
          {group.items.map(item => <GalleryItem key={item.key} item={item} />)}
        </div>)}
        {row.dropEnd && <span className="book-drop-end-marker" aria-hidden="true" />}
        {row.wall && <BookshelfWall row={row.index} wall={row.wall} />}
      </div>)}
    </div>
  </div>
}

function GalleryItem({ item }: { item: GalleryItemModel }) {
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
  return <button type="button" className={item.className} data-pdf-id={item.pdfId} draggable={false}
    style={item.style} title={item.tooltip} onPointerDown={event => item.onPointerDown(event.nativeEvent)}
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

function BookshelfWall({ row, wall }: { row: number; wall: NonNullable<BookshelfRow['wall']> }) {
  return <nav className="bookshelf-wall-sites" aria-label="常用网站" data-wall-shelf-index={row}
    onContextMenu={event => event.stopPropagation()}>
    {wall.marquee && <span className="wall-site-selection-marquee" style={wall.marquee} aria-hidden="true" />}
    {wall.sites.map(site => <a key={site.id}
      className={['bookshelf-wall-site', site.dragging && 'dragging', site.selected && 'selected'].filter(Boolean).join(' ')}
      href={site.url} target="_blank" rel="noopener noreferrer" data-wall-site-id={site.id}
      title={site.tooltip} style={site.style} draggable={false} onDragStart={event => event.preventDefault()}
      onPointerDown={event => site.onPointerDown(event.nativeEvent)} onClick={event => site.onClick(event.nativeEvent)}
      onContextMenu={event => {
        event.preventDefault()
        event.stopPropagation()
        site.onContext(event.nativeEvent)
      }}>
      <span className="bookshelf-wall-site-icon">
        {site.icon ? <img src={site.icon} alt="" draggable={false} loading="lazy"
          onDragStart={event => event.preventDefault()} onError={site.onIconError} /> : <span>{site.fallback}</span>}
      </span>
      {site.title.trim() && <span className="bookshelf-wall-site-title">{site.title}</span>}
    </a>)}
    {wall.toolbar && <div className="wall-site-selection-toolbar" style={wall.toolbar.style} role="toolbar" aria-label="Logo 排版">
      <button type="button" title="自动对齐并等距排列"
        onClick={event => { event.stopPropagation(); wall.toolbar?.align() }}>整理</button>
    </div>}
  </nav>
}
