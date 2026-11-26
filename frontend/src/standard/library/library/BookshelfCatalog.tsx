import React, { useEffect, useRef } from 'react'
import { mountHorizontalToolbar } from '@/components/horizontalToolbar'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { BookshelfGallery, type BookshelfGalleryModel } from './BookshelfGallery'
import { BookshelfDialogs, type BookshelfDialogModel } from './BookshelfDialogs'
import './bookshelfCatalog.css'

export type BookshelfViewMode = 'bookshelf' | 'list' | 'structured'

interface ShelfTab {
  id: string
  title: string
  tooltip: string
  active: boolean
  onSelect: () => void
  onContext: (event: MouseEvent) => void
}

interface CatalogLink {
  key: string
  title: string
  href?: string
  author?: string
  tooltip?: string
  onOpen: (event: MouseEvent) => void
}

interface CatalogRow extends CatalogLink {
  role: string
  location: string
  size: string
  updated: string
  onContext: (event: MouseEvent) => void
}

export type ShelfMenuAction = { label: string; run: () => void; danger?: boolean; separated?: boolean }
export interface ShelfMenu {
  key: string
  x: number
  y: number
  actions: ShelfMenuAction[]
}

export interface BookshelfCatalogModel {
  mode: BookshelfViewMode
  search: string
  owned: ShelfTab[]
  shared: ShelfTab[]
  menus: ShelfMenu[]
  dialogs: BookshelfDialogModel[]
  dropLabel?: string
  importing: boolean
  pending?: string
  failedCollections: string[]
  onRetry: () => void
  onSearch: (value: string) => void
  onSetMode: (value: BookshelfViewMode) => void
  onCreateShelf: () => void
  onFileDragEnter: (event: DragEvent) => void
  onFileDragOver: (event: DragEvent) => void
  onFileDragLeave: () => void
  onFileDrop: (event: DragEvent) => void
  body: { kind: 'gallery'; gallery: BookshelfGalleryModel; setScroller: (node: HTMLElement | null) => void }
    | { kind: 'structured'; links: CatalogLink[]; loading: boolean }
    | { kind: 'list'; rows: CatalogRow[] }
    | { kind: 'empty'; description: string }
}

export function BookshelfCatalog({ model }: { model: BookshelfCatalogModel }) {
  const surface = useRef<HTMLDivElement>(null)
  const tabs = useRef<HTMLElement>(null)
  useEffect(() => {
    const root = surface.current
    if (root) return registerContextMenuSurface(root, { selector: '.library-bookshelf-select, .pdf-row' })
  }, [])
  useEffect(() => {
    const nav = tabs.current
    if (nav) return mountHorizontalToolbar(nav)
  }, [])

  const tab = (item: ShelfTab, shared = false) => <div key={item.id}
    className={`library-bookshelf-tab${shared ? ' is-shared' : ''}${item.active ? ' active' : ''}`}>
    <button type="button" className="library-bookshelf-select" title={item.tooltip}
      aria-current={item.active ? 'page' : undefined} onClick={item.onSelect}
      onContextMenu={event => {
        event.preventDefault()
        item.onContext(event.nativeEvent)
      }}>{item.title}</button>
  </div>
  const mode = (key: BookshelfViewMode, title: string, icon?: 'grid' | 'list') => <button type="button"
    className={`view-switch-button${icon ? '' : ' structured-view-button'}${model.mode === key ? ' active' : ''}`}
    title={icon ? title : undefined} aria-label={icon ? title : undefined}
    aria-pressed={model.mode === key} onClick={() => model.onSetMode(key)}>
    {icon ? <CatalogIcon kind={icon} /> : title}
  </button>

  return <div ref={surface} className="bookshelf-catalog">
    <header className="library-header" inert={model.importing}>
      <a href="/offline-library/" target="_blank" rel="noopener" className="offline-library-link">离线书架</a>
      <nav ref={tabs} className="library-bookshelves horizontal-toolbar" aria-label="书柜">
        {model.owned.map(item => tab(item))}
        <button type="button" className="library-bookshelf-add" title="新建书柜"
          aria-label="新建书柜" onClick={model.onCreateShelf}><CatalogIcon kind="plus" /></button>
        {model.shared.length > 0 && <span className="library-bookshelf-group-label">与我共享</span>}
        {model.shared.map(item => tab(item, true))}
      </nav>
      <div className="library-actions">
        <label className="library-search">
          <CatalogIcon kind="search" />
          <input type="search" aria-label="搜索图书" placeholder="搜索图书" value={model.search}
            onChange={event => model.onSearch(event.currentTarget.value)} />
        </label>
        <div className="view-switch" role="group" aria-label="视图方式">
          {mode('structured', '结构化阅读')}{mode('bookshelf', '书柜视图', 'grid')}{mode('list', '清单视图', 'list')}
        </div>
      </div>
    </header>
    <section className="pdf-library-content" aria-label="图书馆藏书" inert={model.importing}
      onDragEnter={event => model.onFileDragEnter(event.nativeEvent)}
      onDragOver={event => model.onFileDragOver(event.nativeEvent)}
      onDragLeave={model.onFileDragLeave} onDrop={event => model.onFileDrop(event.nativeEvent)}>
      {model.dropLabel && <div className="pdf-drop-indicator" role="status">松开导入到{model.dropLabel}</div>}
      {model.pending && <div className="bookshelf-load-state" role="status">{model.pending}</div>}
      {model.failedCollections.length > 0 && <div className="bookshelf-load-state" role="alert">
        <span>读取失败 · {model.failedCollections.join('、')}</span>
        <button type="button" onClick={model.onRetry}>重试</button>
      </div>}
      <CatalogBody body={model.body} />
    </section>
    {model.importing && <div className="bookshelf-import-mask" role="status">正在导入图书…</div>}
    <BookshelfDialogs dialogs={model.dialogs} />
    {model.menus.map(menu => <div key={menu.key} className={`book-context-menu ${menu.key}-context-menu`}
      role="menu" style={{ left: menu.x, top: menu.y }}
      onPointerDown={event => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
      {menu.actions.map(action => <React.Fragment key={action.label}>
        {action.separated && <div className="book-context-menu-separator" role="separator" />}
        <button type="button" role="menuitem" className={action.danger ? 'danger' : undefined} onClick={action.run}>{action.label}</button>
      </React.Fragment>)}
    </div>)}
  </div>
}

function CatalogBody({ body }: { body: BookshelfCatalogModel['body'] }) {
  if (body.kind === 'gallery') return <BookshelfGallery model={body.gallery} setScroller={body.setScroller} />
  if (body.kind === 'structured') return <div className="structured-library" aria-label="结构化阅读藏书">
    <h2>结构化阅读</h2>
    <p>按章节阅读、搜索正文，随时对照原书。</p>
    <div className="structured-library-books">
      {body.links.map(link => <a key={link.key} href={link.href} className="structured-library-book"
        onClick={event => followInternally(event, link)}>
        <strong>{link.title}</strong>
        {link.author && <span>{link.author}</span>}
        <small>进入结构化阅读 →</small>
      </a>)}
    </div>
    {!body.loading && !body.links.length && <p>当前书柜没有匹配的 PDF 图书。</p>}
  </div>
  if (body.kind === 'empty') return body.description && <div className="pdf-empty">{body.description}</div>
  return <div className="pdf-table-scroll">
    <table className="pdf-table-inner">
      <thead><tr>
        {['藏书', '权限', '阅读位置', '大小', '更新时间'].map(label => <th key={label} scope="col">{label}</th>)}
        <th scope="col" className="pdf-spacer-cell" aria-hidden="true" />
      </tr></thead>
      <tbody>{body.rows.map(row => <tr key={row.key} className={`pdf-row${row.href ? '' : ' skill-book-table-row'}`}
        onContextMenu={event => {
          event.preventDefault()
          event.stopPropagation()
          row.onContext(event.nativeEvent)
        }}>
        <td className="pdf-name-cell">{row.href
          ? <a className="pdf-title-button" href={row.href} title={row.tooltip} target="_blank" rel="noopener noreferrer"
            onClick={event => followInternally(event, row)}><span className="pdf-title">{row.title}</span></a>
          : <button type="button" className="pdf-title-button skill-book-title-button"
            onClick={event => row.onOpen(event.nativeEvent)}><span className="pdf-title">{row.title}</span></button>}
        </td>
        <td className="pdf-role">{row.role}</td>
        <td className="pdf-current-page">{row.location}</td>
        <td className="pdf-size">{row.size}</td>
        <td className="pdf-updated">{row.updated}</td>
        <td className="pdf-spacer-cell" aria-hidden="true" />
      </tr>)}</tbody>
    </table>
  </div>
}

function followInternally(event: React.MouseEvent, link: CatalogLink) {
  if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  link.onOpen(event.nativeEvent)
}

const iconPaths = {
  plus: 'M12 5v14M5 12h14',
  search: 'M20 20l-4-4m2-5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z',
  grid: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  list: 'M8 6h12M8 12h12M8 18h12M4 6h.1M4 12h.1M4 18h.1',
}
function CatalogIcon({ kind }: { kind: keyof typeof iconPaths }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor"
    strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"><path d={iconPaths[kind]} /></svg>
}
