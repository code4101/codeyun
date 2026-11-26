import { createBookshelfImportSession } from './bookshelfImportSession'
import { bookshelfLayoutKey } from './bookshelfLayout'
import { createBookshelfLayoutSession } from './bookshelfLayoutSession'
import { canEditPdfMetadata, createBookshelfEditor } from './bookshelfEditor'
import { canCopyShelfPdf } from './bookshelfCollectionActions'
import { createBookshelfCatalogSession, failedBookshelfCollections, type BookshelfResources } from './bookshelfCatalogSession'
import type { BookshelfCatalogModel, BookshelfViewMode as PdfViewMode, ShelfMenu } from './BookshelfCatalog'
import type { BookshelfGalleryModel, GalleryItemModel } from './BookshelfGallery'
import { clampWallSiteRatio } from './bookshelfWallLayout'
import { createBookshelfWallSession } from './bookshelfWallSession'
import { createBookshelfSitesSession } from './bookshelfSitesSession'
import type { BookshelfWallModel } from './useBookshelfWall'
import {
  type PdfBookshelfOrientation,
  type PdfDocumentSummary,
  type PdfLibraryBookshelf,
  type LibraryFolder,
  type LibraryBookshelfLayoutItem,
  type PdfResourceRole,
} from '@/api/pdfDocuments'
import type { BookshelfDialogModel } from './BookshelfDialogs'
import type { OfflineDownloadTarget } from '@/features/reader/offline/download'
import {
  type SkillBookCatalog,
} from '@/api/skillBooks'
import { readerLocation } from './bookReaderRoute'
import { readerFileTitle } from './readerFileTitle'
import {
  type LinuxDoBookSummary,
} from '@/api/linuxDoBooks'
import { COMMON_SITES_STORAGE_KEY } from './commonSites'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReaderWorkspaceController } from './createReaderWorkspace'
import { readerLocationHref } from './readerWorkspaceView'

interface BookContextMenuState {
  pdfId: number
  x: number
  y: number
}

interface BookshelfContextMenuState {
  bookshelfId: string
  x: number
  y: number
}

interface ShelfContextMenuState {
  shelfIndex: number
  x: number
  y: number
  xRatio: number
  yRatio: number
}

interface SkillBookContextMenuState {
  x: number
  y: number
}

interface LinuxDoBookContextMenuState {
  bookId: string
  x: number
  y: number
}

interface BookshelfBookGroup {
  key: string
  kind: 'single' | 'horizontal-stack' | 'skill-book' | 'linux-do-book' | 'folder'
  documents: PdfDocumentSummary[]
  folder?: LibraryFolder
  linuxDoBook?: LinuxDoBookSummary
}

interface BookshelfPlacementItem extends LibraryBookshelfLayoutItem {
  key: string
  document?: PdfDocumentSummary
  linuxDoBook?: LinuxDoBookSummary
  folder?: LibraryFolder
  skillBook?: SkillBookCatalog
}

interface BookTitleSegment {
  text: string
  combined: boolean
}

const PDF_LIBRARY_VIEW_MODE_KEY = 'codeyun.pdf-library.view-mode'
const BOOK_PAGE_SCALE = 0.32
const MIN_BOOK_HEIGHT = 190
const MAX_BOOK_HEIGHT = 286
const SYSTEM_MIN_SPINE_WIDTH = 16
const SYSTEM_REFERENCE_SPINE_WIDTH = SYSTEM_MIN_SPINE_WIDTH * 4
const MIN_BOOK_INTERACTION_WIDTH = 12
const MIN_SPINE_WIDTH_FOR_TITLE = 22
const MIN_SPINE_WIDTH_FOR_COMPACT_TITLE = 8
const MIN_COMPACT_SPINE_FONT_SIZE = 6
const MIN_SPINE_WIDTH_FOR_BOOKMARK = 14
const MIN_SPINE_FONT_SIZE = 12
const MAX_SPINE_FONT_SIZE = 36
const SPINE_VERTICAL_TEXT_HEIGHT_INSET = 20
const MAX_COMBINED_VERTICAL_TOKEN_LENGTH = 4
const COMPACT_VERTICAL_TOKEN_CELL_RATIO = 0.78
const MIN_TITLE_LENGTH_FOR_SEPARATE_QUALIFIER = 11
const DEFAULT_BOOKSHELF_ROW_COUNT = 1
const TRAILING_EMPTY_BOOKSHELF_ROW_COUNT = 1
const BOOKSHELF_ROW_GROWTH_COUNT = 3
const BOOKSHELF_HORIZONTAL_GROWTH_MIN = 480
const BOOKSHELF_EDGE_THRESHOLD = 72
const BOOKSHELF_DRAG_SCROLL_STEP = 24
const BOOKSHELF_EXPANSION_COOLDOWN_MS = 1200

export function createBookshelfPage({ account, workspace, resolve, push, notify }: {
  account: AccountSession
  workspace: ReaderWorkspaceController
  resolve: (path: string) => string
  push: (path: string) => void
  notify: (kind: 'info' | 'error', message: string) => void
}) {
  const listeners = new Set<() => void>()
  let snapshot: BookshelfCatalogModel | undefined
  let scheduled = false
  let disposed = false

  function invalidate() {
    snapshot = undefined
    if (scheduled || disposed) return
    scheduled = true
    queueMicrotask(() => {
      scheduled = false
      if (!disposed) listeners.forEach(listener => listener())
    })
  }

  let offlineDownloadVisible = false

  let offlineDownloadTarget: OfflineDownloadTarget | null = null

  function openOfflineDownload(target: OfflineDownloadTarget) {
    closeContextMenus()
    offlineDownloadTarget = target
    offlineDownloadVisible = true
    invalidate()
  }

  const currentUserId = () => account.getSnapshot().user?.id ?? null

  const catalogSession = createBookshelfCatalogSession(currentUserId, account.getGeneration)

  const layout = createBookshelfLayoutSession(catalogSession, { owner: currentUserId, generation: account.getGeneration })

  const editor = createBookshelfEditor(catalogSession, {
    owner: currentUserId,
    generation: account.getGeneration,
    settleLayout: layout.settle,
    collection: {
      isAdmin: () => Boolean(account.getSnapshot().user?.is_superuser),
      visiblePdf: matchesPdfSearch,
      openPdf: (book, event) => handleBookClick(event, book),
      openSkill: openSkillBookReader,
    },
  })

  const importer = createBookshelfImportSession(catalogSession, {
    owner: currentUserId,
    generation: account.getGeneration,
    active: () => workspace.getSnapshot().shelfActive,
    settleLayout: layout.settle,
  })

  let catalogState = catalogSession.getSnapshot()

  const loading = () => catalogState.loadingShelves || catalogState.loadingContents

  const bookshelves = () => catalogState.shelves

  function collection<K extends keyof BookshelfResources>(key: K) {
    return () => catalogState.resources[key]
  }

  const ownedBookshelves = () => bookshelves().filter((bookshelf) => bookshelf.is_owned)

  const sharedBookshelves = () => bookshelves().filter((bookshelf) => !bookshelf.is_owned)

  const selectedBookshelfId = () => catalogState.selected

  let bookshelfScrollRef: HTMLElement | null = null

  let bookshelfCanvasMinRowCount = DEFAULT_BOOKSHELF_ROW_COUNT

  const documents = collection('documents')

  let searchText = ''

  let viewMode: PdfViewMode = 'bookshelf'

  const wallSession = createBookshelfWallSession({
    context: () => ({
      owner: currentUserId(), shelf: selectedBookshelfId(), generation: account.getGeneration(),
      owned: selectedBookshelfIsOwned(), active: workspace.getSnapshot().shelfActive,
    }),
    storage: () => localStorage,
    siteIds: (): string[] => sites.getSnapshot().sites.map(site => site.id),
  })

  const sites = createBookshelfSitesSession(wallSession)

  let wallState = wallSession.getSnapshot()

  let bookshelfHorizontalExpansionAllowedAt = 0

  let bookshelfVerticalExpansionAllowedAt = 0

  let bookContextMenu: BookContextMenuState | null = null

  let skillBookContextMenu: SkillBookContextMenuState | null = null

  let linuxDoBookContextMenu: LinuxDoBookContextMenuState | null = null

  let bookshelfContextMenu: BookshelfContextMenuState | null = null

  let shelfContextMenu: ShelfContextMenuState | null = null

  const libraryFolders = collection('folders')

  const skillBookCatalog = collection('skill')

  const skillBookReadingState = collection('skillProgress')

  const linuxDoBooks = collection('ebooks')

  let bookshelfShareVisible = false

  let bookshelfShareBookshelf: PdfLibraryBookshelf | null = null

  const bookCoverImageUrls = () => catalogState.coverUrls

  const selectedBookshelf = () => bookshelves().find(
    (bookshelf) => bookshelf.id === selectedBookshelfId(),
  ) ?? null

  const selectedBookshelfIsOwned = () => Boolean(selectedBookshelf()?.is_owned)

  const contextBookshelf = () => bookshelves().find(
    (bookshelf) => bookshelf.id === bookshelfContextMenu?.bookshelfId,
  ) ?? null

  const normalizedSearchText = () => searchText.trim().toLowerCase()

  function matchesPdfSearch(document: PdfDocumentSummary) {
    const query = normalizedSearchText()
    return !query || document.display_title.toLowerCase().includes(query)
      || document.title.toLowerCase().includes(query)
      || String(document.id).includes(query)
      || document.source_device_id.toLowerCase().includes(query)
      || document.source_absolute_path.toLowerCase().includes(query)
      || accessRoleLabel(document.access?.role).toLowerCase().includes(query)
  }

  const filteredDocuments = () => documents().filter(matchesPdfSearch)

  const showLocalSkillBook = () => {
    const catalog = skillBookCatalog()
    if (!catalog) {
      return false
    }
    const query = normalizedSearchText()
    if (!query) {
      return true
    }
    return [
      catalog.title,
      catalog.author,
      ...catalog.skills.flatMap((skill) => [
        skill.name,
        skill.description,
        ...skill.chapters.map((chapter) => chapter.title),
      ]),
    ].some((value) => value.toLowerCase().includes(query))
  }

  const filteredLinuxDoBooks = () => {
    const query = normalizedSearchText()
    return linuxDoBooks().filter((book) => !query
      || `${book.title}\n${book.author}`.toLowerCase().includes(query))
  }

  const hasVisibleLibraryItems = () => (
    showLocalSkillBook() || filteredDocuments().length > 0 || filteredLinuxDoBooks().length > 0
  )

  const skillBookSpineStyle = () => {
    const catalog = skillBookCatalog()
    const pages = catalog?.estimated_page_count ?? 1
    const currentPage = Math.min(pages, Math.max(1, skillBookReadingState()?.current_page ?? 1))
    const readingProgress = pages > 1 ? (currentPage - 1) / (pages - 1) : 0
    return dynamicBookSpineStyle({
      title: '本地Skill手册',
      author: bookAuthorWithYear(catalog?.author, catalog?.start_date),
      startDate: catalog?.start_date ?? '',
      pageCount: pages,
      pageWidthMm: catalog?.page_width_mm ?? 210,
      pageHeightMm: catalog?.page_height_mm ?? 297,
      orientation: catalog?.bookshelf_placement.orientation ?? 'spine_vertical',
      coverColor: catalog?.cover_color ?? '#315f53',
      readingProgress,
    })
  }

  const filteredDocumentIds = () => new Set(filteredDocuments()
    .filter((document) => !document.bookshelf_placement?.folder_id)
    .map((document) => document.id))

  const foldersByShelf = () => {
    const result = new Map<number, LibraryFolder[]>()
    for (const folder of libraryFolders()) {
      const row = result.get(folder.shelf_index) ?? []
      row.push(folder)
      result.set(folder.shelf_index, row)
    }
    for (const row of result.values()) row.sort((left, right) => left.position_index - right.position_index)
    return result
  }

  const bookshelfRows = () => {
    const ids = filteredDocumentIds()
    return buildBookshelfRows().map(row => row.filter(document => ids.has(document.id)))
  }

  const bookshelfContentRowCount = () => contentDrivenBookshelfRowCount()

  const bookshelfGridStyle = () => ({
    '--bookshelf-canvas-min-width': `${wallState.minWidth}px`,
  })

  function bookshelfGroupPosition(group: BookshelfBookGroup) {
    if (group.kind === 'folder') return group.folder?.position_index ?? Number.MAX_SAFE_INTEGER
    if (group.kind === 'linux-do-book') {
      return group.linuxDoBook?.bookshelf_placement.position_index ?? Number.MAX_SAFE_INTEGER
    }
    if (group.kind === 'skill-book') {
      return skillBookCatalog()?.bookshelf_placement.position_index ?? Number.MAX_SAFE_INTEGER
    }
    return group.documents[0]?.bookshelf_placement?.position_index ?? Number.MAX_SAFE_INTEGER
  }

  const bookshelfDisplayRows = () => {
    const folders = foldersByShelf()
    const ebooks = filteredLinuxDoBooks()
    const skill = skillBookCatalog()
    const showSkill = showLocalSkillBook()
    return bookshelfRows().map((row, shelfIndex) => {
      const groups = buildBookshelfBookGroups(row)
      for (const folder of folders.get(shelfIndex) ?? []) {
        const folderInsertionIndex = groups.findIndex((group) => bookshelfGroupPosition(group) >= folder.position_index)
        groups.splice(folderInsertionIndex < 0 ? groups.length : folderInsertionIndex, 0, {
          key: `folder-${folder.id}`,
          kind: 'folder',
          documents: [],
          folder,
        })
      }
      for (const book of ebooks.filter((item) => (
        !item.bookshelf_placement.folder_id && item.bookshelf_placement.shelf_index === shelfIndex
      ))) {
        const bookInsertionIndex = groups.findIndex(
          (group) => bookshelfGroupPosition(group) >= book.bookshelf_placement.position_index,
        )
        groups.splice(bookInsertionIndex < 0 ? groups.length : bookInsertionIndex, 0, {
          key: `linux-do-book-${book.id}`,
          kind: 'linux-do-book',
          documents: [],
          linuxDoBook: book,
        })
      }
      const placement = skill?.bookshelf_placement
      if (!showSkill || !placement || placement.folder_id || placement.shelf_index !== shelfIndex) {
        return groups
      }
      const insertionIndex = groups.findIndex((group) => bookshelfGroupPosition(group) >= placement.position_index)
      groups.splice(insertionIndex < 0 ? groups.length : insertionIndex, 0, {
        key: `skill-book-${skill?.id ?? 'local'}`,
        kind: 'skill-book',
        documents: [],
      })
      return groups
    })
  }

  function placementItemsForGroup(group: BookshelfBookGroup): BookshelfPlacementItem[] {
    if (group.kind === 'linux-do-book' && group.linuxDoBook) {
      return [{
        key: group.key,
        resource_type: 'book_asset',
        resource_id: group.linuxDoBook.id,
        shelf_index: group.linuxDoBook.bookshelf_placement.shelf_index,
        position_index: group.linuxDoBook.bookshelf_placement.position_index,
        linuxDoBook: group.linuxDoBook,
      }]
    }
    const skill = skillBookCatalog()
    if (group.kind === 'skill-book' && skill) {
      return [{
        key: group.key,
        resource_type: 'book_asset',
        resource_id: skill.asset_id,
        shelf_index: skill.bookshelf_placement.shelf_index,
        position_index: skill.bookshelf_placement.position_index,
        skillBook: skill,
      }]
    }
    if (group.kind === 'folder' && group.folder) {
      return [{
        key: group.key,
        resource_type: 'folder',
        resource_id: group.folder.id,
        shelf_index: group.folder.shelf_index,
        position_index: group.folder.position_index,
        folder: group.folder,
      }]
    }
    return group.documents.map((document) => ({
      key: `book-${document.id}`,
      resource_type: 'pdf' as const,
      resource_id: `${document.id}`,
      shelf_index: document.bookshelf_placement?.shelf_index ?? 0,
      position_index: document.bookshelf_placement?.position_index ?? 0,
      document,
    }))
  }

  function syncRuanyfWeeklyCommonSiteUrl(books: LinuxDoBookSummary[] = linuxDoBooks()) {
    const weekly = books.find(book => book.id.startsWith('ruanyf-weekly:'))
    if (weekly) sites.syncWeekly(Number(weekly.latest_issue), weekly.bookshelf_placement.shelf_index)
  }

  function loadBookshelfWallSites() {
    sites.reload()
    syncRuanyfWeeklyCommonSiteUrl()
  }

  function handleCommonSitesStorage(event: StorageEvent) {
    if (event.key === COMMON_SITES_STORAGE_KEY) loadBookshelfWallSites()
  }

  function extendBookshelfDownward() {
    const now = Date.now()
    if (now < bookshelfVerticalExpansionAllowedAt) return
    bookshelfVerticalExpansionAllowedAt = now + BOOKSHELF_EXPANSION_COOLDOWN_MS
    bookshelfCanvasMinRowCount = Math.max(
      bookshelfCanvasMinRowCount + BOOKSHELF_ROW_GROWTH_COUNT,
      bookshelfDisplayRows().length + BOOKSHELF_ROW_GROWTH_COUNT,
    )
    invalidate()
  }

  function extendBookshelfRightward(scroller: HTMLElement) {
    const now = Date.now()
    if (now < bookshelfHorizontalExpansionAllowedAt) return
    const from = scroller.querySelector<HTMLElement>('.bookshelf-wall-sites')?.offsetWidth ?? 0
    const growth = Math.max(BOOKSHELF_HORIZONTAL_GROWTH_MIN, Math.round(scroller.clientWidth * 0.75))
    const { minWidth, scope } = wallState
    if (wallSession.expand(scope, Math.max(minWidth, scroller.scrollWidth) + growth, from)) {
      bookshelfHorizontalExpansionAllowedAt = now + BOOKSHELF_EXPANSION_COOLDOWN_MS
    }
  }

  function handleBookshelfScroll(scroller: HTMLElement, dragging: boolean) {
    closeBookContextMenu()
    const remainingBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
    if (scroller.scrollHeight > scroller.clientHeight && remainingBottom <= BOOKSHELF_EDGE_THRESHOLD) {
      extendBookshelfDownward()
    } else if (
      scroller.scrollTop <= BOOKSHELF_EDGE_THRESHOLD
      && !dragging
    ) {
      const rows = bookshelfContentRowCount()
      if (bookshelfCanvasMinRowCount !== rows) {
        bookshelfCanvasMinRowCount = rows
        invalidate()
      }
    }
    const remainingRight = scroller.scrollWidth - scroller.scrollLeft - scroller.clientWidth
    if (scroller.scrollWidth > scroller.clientWidth && remainingRight <= BOOKSHELF_EDGE_THRESHOLD) {
      extendBookshelfRightward(scroller)
    }
  }

  function growBookshelfNearPointer(event: Pick<PointerEvent | DragEvent, 'clientX' | 'clientY'>) {
    const scroller = bookshelfScrollRef
    if (!scroller) return
    const bounds = scroller.getBoundingClientRect()
    const nearRight = event.clientX >= bounds.right - BOOKSHELF_EDGE_THRESHOLD
    const nearBottom = event.clientY >= bounds.bottom - BOOKSHELF_EDGE_THRESHOLD
    if (nearRight) {
      const remainingRight = scroller.scrollWidth - scroller.scrollLeft - scroller.clientWidth
      if (remainingRight <= BOOKSHELF_EDGE_THRESHOLD) extendBookshelfRightward(scroller)
      scroller.scrollLeft += BOOKSHELF_DRAG_SCROLL_STEP
    }
    if (nearBottom) {
      const remainingBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
      if (remainingBottom <= BOOKSHELF_EDGE_THRESHOLD) extendBookshelfDownward()
      scroller.scrollTop += BOOKSHELF_DRAG_SCROLL_STEP
    }
    if (event.clientX <= bounds.left + BOOKSHELF_EDGE_THRESHOLD) {
      scroller.scrollLeft -= BOOKSHELF_DRAG_SCROLL_STEP
    }
    if (event.clientY <= bounds.top + BOOKSHELF_EDGE_THRESHOLD) {
      scroller.scrollTop -= BOOKSHELF_DRAG_SCROLL_STEP
    }
  }

  function openNewWallSiteEditor() {
    const menu = shelfContextMenu
    if (!menu) return
    const { shelfIndex, xRatio, yRatio } = menu
    closeContextMenus()
    sites.beginCreate(wallState.scope, { shelfIndex, xRatio, yRatio })
  }

  function accessRoleLabel(role?: PdfResourceRole | null) {
    switch (role) {
      case 'manager':
        return '可管理'
      case 'editor':
        return '可编辑'
      case 'viewer':
        return '只读'
      case 'deny':
        return '无权限'
      default:
        return '未知'
    }
  }

  function skillBookTooltip() {
    const catalog = skillBookCatalog()
    const progress = skillBookReadingState()
    if (!catalog) {
      return '本地 Skill 手册'
    }
    return [
      tooltipField('书名', catalog.title),
      tooltipField('作者', catalog.author),
      ...(catalog.start_date ? [tooltipField('起始时间', catalog.start_date)] : []),
      tooltipField('开本', `${catalog.page_format}（${catalog.page_width_mm} × ${catalog.page_height_mm} mm）`),
      tooltipField('目录', `${catalog.skill_count} 个 Skill / ${catalog.chapter_count} 篇`),
      tooltipField('页数', `${catalog.estimated_page_count} 页`),
      ...(progress?.updated_at
        ? [tooltipField('页码', `${progress.current_page}/${catalog.estimated_page_count}`)]
        : []),
      tooltipField('内容', '按需读取本地最新文件'),
    ].join('\n')
  }

  function openSkillBookReader() {
    void workspace.open({ kind: 'skill', id: 'local-skill', title: skillBookCatalog()?.title, bookshelfId: selectedBookshelfId() }).catch(() => undefined)
  }

  function openLinuxDoBookReader(bookId: string) {
    const book = linuxDoBooks().find(book => book.id === bookId)
    const shelf = selectedBookshelf()
    const readingMode = book?.bookshelf_placement.article_reading_mode ?? shelf?.article_reading_mode ?? 'scroll'
    void workspace.open({
      kind: 'ebook', id: bookId, title: book ? readerFileTitle(book.title, book.original_filename, book.format) : undefined,
      bookshelfId: selectedBookshelfId(), pageSize: shelf?.logical_page_target_characters ?? 1600, readingMode,
    }).catch(() => undefined)
  }

  function linuxDoBookTooltip(book: LinuxDoBookSummary) {
    return [
      tooltipField('书名', book.title),
      ...(book.author ? [tooltipField('作者', book.author)] : []),
      ...(book.start_date ? [tooltipField('起始时间', book.start_date)] : []),
      tooltipField('页数', `${book.estimated_page_count} 页`),
    ].join('\n')
  }

  function bookAuthorWithYear(author: string | null | undefined, startDate: string | null | undefined) {
    const normalizedAuthor = author?.trim() ?? ''
    const year = bookStartYear(startDate)
    if (normalizedAuthor && year) return `${normalizedAuthor} · ${year}`
    return normalizedAuthor || year
  }

  function bookStartYear(startDate: string | null | undefined) {
    return startDate?.trim().match(/^\d{4}/)?.[0] ?? ''
  }

  function openLinuxDoBookContextMenu(event: MouseEvent, bookId: string) {
    event.preventDefault()
    event.stopPropagation()
    closeContextMenus()
    const menuWidth = 128
    const menuHeight = 124
    linuxDoBookContextMenu = {
      bookId,
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
    }
    invalidate()
  }

  function deleteContextLinuxDoBook() {
    const id = linuxDoBookContextMenu?.bookId
    linuxDoBookContextMenu = null
    if (id) editor.open({ kind: 'delete-ebook', id })
    invalidate()
  }

  function openLinuxDoBookMetadataEditor() {
    const id = linuxDoBookContextMenu?.bookId
    linuxDoBookContextMenu = null
    if (id) editor.open({ kind: 'ebook-metadata', id })
    invalidate()
  }

  function linuxDoBookSpineStyle(book: LinuxDoBookSummary) {
    const readingState = book.reading_state
    const readingProgress = readingState?.updated_at
      ? (Math.max(1, readingState.current_page) - 1)
        / Math.max(1, readingState.page_count - 1)
      : 0
    return dynamicBookSpineStyle({
      title: book.title,
      author: bookAuthorWithYear(book.author, book.start_date),
      startDate: book.start_date,
      pageCount: book.estimated_page_count,
      pageWidthMm: 210,
      pageHeightMm: 297,
      orientation: book.bookshelf_placement.orientation,
      coverColor: book.cover_color,
      readingProgress,
    })
  }

  function openSkillBookContextMenu(event: MouseEvent) {
    event.preventDefault()
    event.stopPropagation()
    if (!skillBookCatalog()) {
      return
    }
    closeContextMenus()
    const menuWidth = 128
    const menuHeight = 124
    skillBookContextMenu = {
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
    }
    invalidate()
  }

  function deleteContextSkillBook() {
    const id = skillBookCatalog()?.asset_id
    skillBookContextMenu = null
    if (id) editor.open({ kind: 'delete-skill', id })
    invalidate()
  }

  function openSkillBookMetadataEditor() {
    skillBookContextMenu = null
    const id = skillBookCatalog()?.asset_id
    if (id) editor.open({ kind: 'skill-metadata', id })
    invalidate()
  }

  function formatDateTime(timestamp?: number | null) {
    if (!timestamp) {
      return '-'
    }
    const date = new Date(timestamp * 1000)
    const year = date.getFullYear()
    const month = String(date.getMonth() + 1).padStart(2, '0')
    const day = String(date.getDate()).padStart(2, '0')
    const hour = String(date.getHours()).padStart(2, '0')
    const minute = String(date.getMinutes()).padStart(2, '0')
    return `${year}-${month}-${day} ${hour}:${minute}`
  }

  function formatFileSize(sizeBytes?: number | null) {
    if (!sizeBytes || sizeBytes <= 0) {
      return '-'
    }
    const units = ['B', 'KB', 'MB', 'GB']
    let value = sizeBytes
    let unitIndex = 0
    while (value >= 1024 && unitIndex < units.length - 1) {
      value /= 1024
      unitIndex += 1
    }
    const precision = value >= 10 || unitIndex === 0 ? 0 : 1
    return `${value.toFixed(precision)} ${units[unitIndex]}`
  }

  function formatCurrentPage(document: PdfDocumentSummary) {
    const page = document.my_state?.current_page
    return page && page >= 1 ? `第 ${page} 页` : '-'
  }

  function resolvePdfHref(pdfId: number) {
    return resolve(readerLocationHref(readerLocation({ kind: 'pdf', id: String(pdfId) })))
  }

  function setViewMode(mode: PdfViewMode) {
    viewMode = mode
    invalidate()
    localStorage.setItem(PDF_LIBRARY_VIEW_MODE_KEY, mode)
  }

  function restoreViewMode() {
    const savedMode = localStorage.getItem(PDF_LIBRARY_VIEW_MODE_KEY)
    if (savedMode === 'bookshelf' || savedMode === 'list' || savedMode === 'structured') {
      viewMode = savedMode
    }
  }

  function spineTone(document: PdfDocumentSummary) {
    return `tone-${Math.abs(document.id) % 6}`
  }

  function parseHexColor(color?: string | null): [number, number, number] | null {
    const match = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(color?.trim() ?? '')
    if (!match) return null
    const hex = match[1]
    const expanded = hex.length <= 4
      ? Array.from(hex.slice(0, 3), channel => channel + channel).join('')
      : hex.slice(0, 6)
    const value = Number.parseInt(expanded, 16)
    return [
      (value >> 16) & 255,
      (value >> 8) & 255,
      value & 255,
    ]
  }

  function relativeLuminance([red, green, blue]: [number, number, number]) {
    const linearChannel = (channel: number) => {
      const srgb = channel / 255
      return srgb <= 0.04045
        ? srgb / 12.92
        : ((srgb + 0.055) / 1.055) ** 2.4
    }
    return linearChannel(red) * 0.2126
      + linearChannel(green) * 0.7152
      + linearChannel(blue) * 0.0722
  }

  function contrastRatio(left: number, right: number) {
    const lighter = Math.max(left, right)
    const darker = Math.min(left, right)
    return (lighter + 0.05) / (darker + 0.05)
  }

  function coverInkColor(coverColor?: string | null) {
    const background = parseHexColor(coverColor)
    if (!background) return '#ffffff'
    const darkInk = '#000000'
    const lightInk = '#ffffff'
    const backgroundLuminance = relativeLuminance(background)
    const darkLuminance = relativeLuminance(parseHexColor(darkInk)!)
    const lightLuminance = relativeLuminance(parseHexColor(lightInk)!)
    return contrastRatio(backgroundLuminance, darkLuminance)
      >= contrastRatio(backgroundLuminance, lightLuminance)
      ? darkInk
      : lightInk
  }

  function bookOrientation(document: PdfDocumentSummary): PdfBookshelfOrientation {
    return document.bookshelf_placement?.orientation ?? 'spine_vertical'
  }

  function bookOrientationClass(document: PdfDocumentSummary) {
    return `orientation-${bookOrientation(document).replace('_', '-')}`
  }

  function isSeparateVolumeQualifier(qualifier: string) {
    const content = qualifier.slice(1, -1)
    return /^(?:第[一二三四五六七八九十百千万\d]+[卷册]|[上中下](?:卷|册)?|全[一二三四五六七八九十百千万\d]+卷)$/.test(content)
  }

  function bookSpineTitleParts(document: PdfDocumentSummary) {
    const title = document.display_title.trim()
    if (bookOrientation(document) !== 'spine_vertical') {
      return { title, qualifier: '' }
    }

    const verticalTitle = title
      .replace(/\s+/g, '')
      .replace(/\(/g, '（')
      .replace(/\)/g, '）')
    const qualifierMatch = /^(.*?)(（[^（）]+）)$/.exec(verticalTitle)
    if (
      qualifierMatch
      && Array.from(verticalTitle).length >= MIN_TITLE_LENGTH_FOR_SEPARATE_QUALIFIER
      && qualifierMatch[1]
      && isSeparateVolumeQualifier(qualifierMatch[2])
    ) {
      return { title: qualifierMatch[1], qualifier: qualifierMatch[2] }
    }
    return { title: verticalTitle, qualifier: '' }
  }

  function bookSpineTitle(document: PdfDocumentSummary) {
    return bookSpineTitleParts(document).title
  }

  function bookSpineQualifier(document: PdfDocumentSummary) {
    return bookSpineTitleParts(document).qualifier
  }

  function verticalTitleSegments(title: string) {
    const segments: BookTitleSegment[] = []
    const tokenPattern = /[A-Za-z0-9]+(?:[.+_-][A-Za-z0-9]+)*|[:：]/g
    let cursor = 0
    for (const match of title.matchAll(tokenPattern)) {
      const index = match.index ?? 0
      if (index > cursor) {
        segments.push({ text: title.slice(cursor, index), combined: false })
      }
      const token = match[0]
      segments.push({
        text: token,
        combined: !/^[:：]$/.test(token) && Array.from(token).length <= MAX_COMBINED_VERTICAL_TOKEN_LENGTH,
      })
      cursor = index + token.length
    }
    if (cursor < title.length) {
      segments.push({ text: title.slice(cursor), combined: false })
    }
    return segments.length ? segments : [{ text: title, combined: false }]
  }

  function bookSpineTitleSegments(document: PdfDocumentSummary) {
    const title = bookSpineTitle(document)
    if (bookOrientation(document) !== 'spine_vertical') {
      return [{ text: title, combined: false }] satisfies BookTitleSegment[]
    }
    return verticalTitleSegments(title)
  }

  function isCompactVerticalToken(segment: BookTitleSegment) {
    return !segment.combined && /^[A-Za-z0-9]+(?:[.+_-][A-Za-z0-9]+)*$/.test(segment.text)
  }

  function bookTitleSegmentCellCount(segment: BookTitleSegment) {
    if (/^[:：]$/.test(segment.text)) {
      return 0.5
    }
    if (segment.combined) {
      return 1
    }
    const glyphCount = Array.from(segment.text).length
    if (!isCompactVerticalToken(segment) || glyphCount <= 1) {
      return glyphCount
    }
    return 1 + (glyphCount - 1) * COMPACT_VERTICAL_TOKEN_CELL_RATIO
  }

  function verticalTitleCellCount(title: string) {
    return verticalTitleSegments(title).reduce(
      (count, segment) => count + bookTitleSegmentCellCount(segment),
      0,
    )
  }

  function bookTitleCellCount(document: PdfDocumentSummary) {
    if (bookOrientation(document) !== 'spine_vertical') {
      return Array.from(document.display_title.replace(/\s+/g, '')).length
    }
    return bookSpineTitleSegments(document).reduce(
      (count, segment) => count + bookTitleSegmentCellCount(segment),
      0,
    )
  }

  function bookSpineDisplayTitleSegments(document: PdfDocumentSummary) {
    const segments = bookSpineTitleSegments(document)
    if (bookOrientation(document) !== 'spine_vertical') {
      return segments
    }

    const { bookHeight } = bookPhysicalGeometry(document)
    const titleFontSize = bookTitleFontSize(document)
    const maximumCellCount = Math.max(
      2,
      Math.floor((bookHeight - SPINE_VERTICAL_TEXT_HEIGHT_INSET) / titleFontSize),
    )
    if (bookTitleCellCount(document) <= maximumCellCount) {
      return segments
    }

    const visibleCellCount = maximumCellCount - 1
    const visibleSegments: BookTitleSegment[] = []
    let usedCellCount = 0
    for (const segment of segments) {
      if (usedCellCount >= visibleCellCount) {
        break
      }
      if (segment.combined || /^[:：]$/.test(segment.text)) {
        visibleSegments.push(segment)
        usedCellCount += bookTitleSegmentCellCount(segment)
        continue
      }
      const availableCellCount = visibleCellCount - usedCellCount
      const segmentGlyphs = Array.from(segment.text)
      const visibleGlyphCount = isCompactVerticalToken(segment)
        ? Math.min(
            segmentGlyphs.length,
            availableCellCount < 1
              ? 0
              : 1 + Math.floor((availableCellCount - 1) / COMPACT_VERTICAL_TOKEN_CELL_RATIO),
          )
        : Math.min(segmentGlyphs.length, Math.floor(availableCellCount))
      const visibleText = segmentGlyphs.slice(0, visibleGlyphCount).join('')
      if (visibleText) {
        visibleSegments.push({ text: visibleText, combined: false })
        usedCellCount += bookTitleSegmentCellCount({ text: visibleText, combined: false })
      }
    }
    visibleSegments.push({ text: '⋮', combined: false })
    return visibleSegments
  }

  function millimetersToPoints(value: number) {
    return value * 72 / 25.4
  }

  function physicalBookHeight(pageHeightPoints: number) {
    return Math.min(
      MAX_BOOK_HEIGHT,
      Math.max(MIN_BOOK_HEIGHT, Math.round(pageHeightPoints * BOOK_PAGE_SCALE)),
    )
  }

  function systemBookSpineGeometry(pageCount: number) {
    const safePageCount = Math.max(1, pageCount)
    const spineWidth = Math.round(
      SYSTEM_MIN_SPINE_WIDTH * (1 + Math.log10(safePageCount)),
    )
    const baseSpineWidth = spineWidth
    return { baseSpineWidth, spineWidth }
  }

  function dynamicBookOrientationClass(orientation: PdfBookshelfOrientation | undefined) {
    return `orientation-${(orientation ?? 'spine_vertical').replace('_', '-')}`
  }

  function dynamicBookSpineStyle(options: {
    title: string
    author: string
    startDate?: string
    pageCount: number
    pageWidthMm: number
    pageHeightMm: number
    orientation: PdfBookshelfOrientation
    coverColor: string
    readingProgress: number
  }) {
    const pageCount = Math.max(1, options.pageCount)
    const pageHeightPoints = millimetersToPoints(options.pageHeightMm)
    const pageWidthPoints = millimetersToPoints(options.pageWidthMm)
    const bookHeight = physicalBookHeight(pageHeightPoints)
    const { baseSpineWidth, spineWidth } = systemBookSpineGeometry(pageCount)
    const screenScale = bookHeight / pageHeightPoints
    const pageDepth = Math.min(210, Math.max(120, Math.round(pageWidthPoints * screenScale)))
    const titleGlyphCount = Math.max(4, verticalTitleCellCount(options.title))
    let titleFontSize = physicalSpineTitleFontSize(
      baseSpineWidth,
      spineWidth,
      bookHeight,
      titleGlyphCount,
    )
    if (options.orientation === 'spine_vertical') {
      titleFontSize = verticalSpineTitleFontSize(spineWidth, titleFontSize)
    } else if (options.orientation === 'spine_horizontal') {
      titleFontSize = Math.min(
        titleFontSize,
        Math.max(MIN_SPINE_FONT_SIZE, Math.floor((bookHeight - 30) / titleGlyphCount * 0.95)),
      )
    }
    const itemWidth = options.orientation === 'spine_vertical'
      ? Math.max(spineWidth, MIN_BOOK_INTERACTION_WIDTH)
      : options.orientation === 'spine_horizontal'
        ? bookHeight
        : pageDepth
    const showTitle = options.orientation === 'cover_front'
      || spineWidth >= (options.orientation === 'spine_vertical'
        ? MIN_SPINE_WIDTH_FOR_COMPACT_TITLE
        : MIN_SPINE_WIDTH_FOR_TITLE)
    const compactVerticalTitle = options.orientation === 'spine_vertical'
      && spineWidth < MIN_SPINE_WIDTH_FOR_TITLE
    const author = options.author.trim()
    const authorFontSize = Math.min(15, Math.max(10, Math.round(titleFontSize * 0.48)))
    const coverFontSize = Math.min(28, Math.max(16, Math.round(Math.min(pageDepth / 6, bookHeight / 8))))
    const showAuthor = showTitle && Boolean(author) && (
      options.orientation !== 'spine_vertical'
      || spineWidth >= titleFontSize + authorFontSize + 8
    )
    const readingProgress = Math.max(0, Math.min(1, options.readingProgress))
    return {
      '--spine-width': `${spineWidth}px`,
      '--spine-height': `${bookHeight}px`,
      '--page-depth': `${pageDepth}px`,
      '--cover-flat-height': `${bookHeight}px`,
      '--book-item-width': `${itemWidth}px`,
      '--spine-font-size': `${titleFontSize}px`,
      '--cover-font-size': `${coverFontSize}px`,
      '--book-title-display': showTitle ? 'block' : 'none',
      '--book-spine-inline-padding': showTitle && !compactVerticalTitle ? '5px' : '0px',
      '--book-spine-title-line-height': compactVerticalTitle ? '1' : '1.35',
      '--book-spine-title-scale-x': '1',
      '--book-spine-justify-content': 'center',
      '--book-author-display': showAuthor ? 'block' : 'none',
      '--book-start-year-display': options.startDate && !showAuthor ? 'block' : 'none',
      '--book-author-font-size': `${authorFontSize}px`,
      '--book-cover-color': options.coverColor,
      '--book-cover-ink': coverInkColor(options.coverColor),
      '--book-physical-border-width': '1px',
      '--book-lean': '0deg',
      '--book-reading-progress': `${((1 - readingProgress) * 100).toFixed(2)}%`,
      '--book-cover-bookmark-progress': `${(readingProgress * 100).toFixed(2)}%`,
    }
  }

  function physicalSpineTitleFontSize(
    baseSpineWidth: number,
    spineWidth: number,
    bookHeight: number,
    titleCellCount: number,
  ) {
    const widthRatio = (baseSpineWidth - SYSTEM_MIN_SPINE_WIDTH)
      / (SYSTEM_REFERENCE_SPINE_WIDTH - SYSTEM_MIN_SPINE_WIDTH)
    const heightRatio = (bookHeight - MIN_BOOK_HEIGHT) / (MAX_BOOK_HEIGHT - MIN_BOOK_HEIGHT)
    const sizeRatio = Math.min(1, Math.max(0, widthRatio * 0.75 + heightRatio * 0.25))
    const glyphCount = Math.max(4, titleCellCount)
    const widthFontLimit = spineWidth * 0.46
    const heightFontLimit = (bookHeight - SPINE_VERTICAL_TEXT_HEIGHT_INSET) / glyphCount
    const geometryFontLimit = MIN_SPINE_FONT_SIZE
      + (MAX_SPINE_FONT_SIZE - MIN_SPINE_FONT_SIZE) * (0.45 + sizeRatio * 0.55)
    return Math.floor(Math.min(
      MAX_SPINE_FONT_SIZE,
      Math.max(
        MIN_SPINE_FONT_SIZE,
        Math.min(widthFontLimit, heightFontLimit, geometryFontLimit),
      ),
    ))
  }

  function verticalSpineTitleFontSize(spineWidth: number, preferredFontSize: number) {
    if (spineWidth >= MIN_SPINE_WIDTH_FOR_TITLE) {
      return preferredFontSize
    }
    return Math.min(
      preferredFontSize,
      Math.max(MIN_COMPACT_SPINE_FONT_SIZE, Math.floor(spineWidth - 2)),
    )
  }

  function bookPhysicalGeometry(document: PdfDocumentSummary) {
    const metadata = document.metadata
    const pageHeight = metadata?.status === 'ready' && metadata.page_height_points
      ? metadata.page_height_points
      : 792
    const pageWidth = metadata?.status === 'ready' && metadata.page_width_points
      ? metadata.page_width_points
      : 612
    const pageCount = metadata?.status === 'ready' && metadata.page_count
      ? metadata.page_count
      : 400
    const bookHeight = physicalBookHeight(pageHeight)
    // Every resource type shares the same system-owned logarithmic page-to-thickness
    // mapping. Interaction width remains separate from the visual spine width.
    const { baseSpineWidth, spineWidth } = systemBookSpineGeometry(
      pageCount,
    )
    const screenScale = bookHeight / pageHeight
    const pageDepth = Math.min(210, Math.max(120, Math.round(pageWidth * screenScale)))
    return { pageCount, bookHeight, baseSpineWidth, spineWidth, pageDepth }
  }

  function bookTitleFontSize(document: PdfDocumentSummary) {
    const { bookHeight, baseSpineWidth, spineWidth } = bookPhysicalGeometry(document)
    const titleGlyphCount = Math.max(4, bookTitleCellCount(document))
    let titleFontSize = physicalSpineTitleFontSize(
      baseSpineWidth,
      spineWidth,
      bookHeight,
      bookTitleCellCount(document),
    )
    const orientation = bookOrientation(document)
    if (orientation === 'spine_vertical' && bookSpineQualifier(document)) {
      const availableWidth = Math.max(0, spineWidth - 13)
      while (titleFontSize > MIN_SPINE_FONT_SIZE) {
        const qualifierFontSize = Math.min(14, Math.max(10, Math.round(titleFontSize * 0.58)))
        if (titleFontSize * 1.35 + qualifierFontSize * 1.2 <= availableWidth) {
          break
        }
        titleFontSize -= 1
      }
    }
    if (orientation === 'spine_horizontal') {
      titleFontSize = Math.min(
        titleFontSize,
        Math.max(MIN_SPINE_FONT_SIZE, Math.floor((bookHeight - 30) / titleGlyphCount * 0.95)),
      )
    }
    return titleFontSize
  }

  function bookSpineStyle(document: PdfDocumentSummary) {
    const {
      pageCount,
      bookHeight,
      spineWidth,
      pageDepth,
    } = bookPhysicalGeometry(document)
    const metadata = document.metadata
    const titleGlyphCount = Math.max(4, bookTitleCellCount(document))
    const orientation = bookOrientation(document)
    const preferredTitleFontSize = bookTitleFontSize(document)
    const titleFontSize = orientation === 'spine_vertical'
      ? verticalSpineTitleFontSize(spineWidth, preferredTitleFontSize)
      : preferredTitleFontSize
    const itemWidth = orientation === 'spine_vertical'
      ? Math.max(spineWidth, MIN_BOOK_INTERACTION_WIDTH)
      : orientation === 'spine_horizontal'
        ? bookHeight
        : pageDepth
    const showTitle = orientation === 'cover_front'
      || spineWidth >= (orientation === 'spine_vertical'
        ? MIN_SPINE_WIDTH_FOR_COMPACT_TITLE
        : MIN_SPINE_WIDTH_FOR_TITLE)
    const compactVerticalTitle = orientation === 'spine_vertical'
      && spineWidth < MIN_SPINE_WIDTH_FOR_TITLE
    const physicalBorderWidth = orientation === 'cover_front' || spineWidth >= 2 ? 1 : 0
    const coverFlatHeight = bookHeight
    const coverFontSize = Math.min(28, Math.max(16, Math.round(Math.min(pageDepth / 6, coverFlatHeight / 8))))
    const author = bookAuthorWithYear(document.display_author, document.start_date)
    const authorGlyphCount = Array.from(author.replace(/\s+/g, '')).length
    const authorFontSize = Math.min(15, Math.max(10, Math.round(titleFontSize * 0.48)))
    const qualifier = bookSpineQualifier(document)
    const qualifierFontSize = Math.min(14, Math.max(10, Math.round(titleFontSize * 0.58)))
    const horizontalAuthorWidth = authorGlyphCount * authorFontSize * 0.9
    const horizontalTwoLineHeight = titleFontSize * 1.35 + authorFontSize * 1.25 + 18
    const verticalColumnCount = qualifier ? 3 : 2
    const verticalAuthorRequiredWidth = titleFontSize
      + authorFontSize
      + (qualifier ? qualifierFontSize : 0)
      + (verticalColumnCount - 1) * 2
      + 8
      + physicalBorderWidth * 2
    const showAuthor = showTitle && authorGlyphCount > 0 && (
      orientation === 'spine_vertical'
        ? spineWidth >= verticalAuthorRequiredWidth
        : orientation === 'spine_horizontal'
          ? spineWidth >= horizontalTwoLineHeight
            && bookHeight - 24 >= horizontalAuthorWidth
          : bookHeight - 40 >= Math.ceil(
            titleGlyphCount * coverFontSize * 0.95 / Math.max(pageDepth - 32, 1),
          ) * coverFontSize * 1.45 + authorFontSize * 1.35 + 12
    )
    const currentPage = Math.max(1, Math.min(document.my_state?.current_page ?? 1, pageCount))
    const readingProgress = pageCount <= 1 ? 1 : (currentPage - 1) / (pageCount - 1)
    // When the spine faces the reader, early pages sit by the right cover;
    // the bookmark therefore travels from right to left as reading advances.
    const bookmarkPagePosition = 1 - readingProgress
    const bookmarkTilt = [-1.1, -0.45, 0.25, 0.85][Math.abs(document.id) % 4]
    const coverImageUrl = bookCoverImageUrls().get(document.id)
    return {
      '--spine-width': `${spineWidth}px`,
      '--spine-height': `${bookHeight}px`,
      '--spine-font-size': `${titleFontSize}px`,
      '--page-depth': `${pageDepth}px`,
      '--cover-flat-height': `${coverFlatHeight}px`,
      '--book-item-width': `${itemWidth}px`,
      '--book-title-display': showTitle ? 'block' : 'none',
      '--book-qualifier-display': showTitle && !compactVerticalTitle ? 'block' : 'none',
      '--book-spine-inline-padding': showAuthor && orientation === 'spine_vertical'
        ? '4px'
        : showTitle && !compactVerticalTitle ? '5px' : '0px',
      '--book-spine-title-line-height': compactVerticalTitle || (showAuthor && orientation === 'spine_vertical')
        ? '1'
        : '1.35',
      '--book-spine-block-padding': showTitle ? '7px' : '0px',
      '--book-spine-justify-content': 'center',
      '--book-physical-border-width': `${physicalBorderWidth}px`,
      '--cover-font-size': `${coverFontSize}px`,
      '--book-author-font-size': `${authorFontSize}px`,
      '--book-author-display': showAuthor ? 'block' : 'none',
      '--book-author-line-height': showAuthor && orientation === 'spine_vertical' ? '1' : '1.2',
      '--book-start-year-display': document.start_date && !showAuthor ? 'block' : 'none',
      '--book-qualifier-font-size': `${qualifierFontSize}px`,
      '--book-qualifier-line-height': showAuthor && orientation === 'spine_vertical' ? '1' : '1.2',
      '--book-lean': '0deg',
      '--book-reading-progress': `${(bookmarkPagePosition * 100).toFixed(2)}%`,
      '--book-cover-bookmark-progress': `${(readingProgress * 100).toFixed(2)}%`,
      '--book-bookmark-tilt': `${bookmarkTilt}deg`,
      '--book-cover-color': document.appearance.cover_color_override ?? metadata.cover_average_color ?? undefined,
      '--book-cover-ink': coverInkColor(document.appearance.cover_color_override ?? metadata.cover_average_color),
      '--book-cover-image': coverImageUrl ? `url("${coverImageUrl}")` : undefined,
    }
  }

  function wrapTooltipValue(value: string, maxDisplayWidth = 22) {
    const lines: string[] = []
    let line = ''
    let lineWidth = 0
    for (const character of Array.from(value)) {
      const characterWidth = /^[\x00-\xff]$/.test(character) ? 1 : 2
      if (line && lineWidth + characterWidth > maxDisplayWidth) {
        lines.push(line)
        line = ''
        lineWidth = 0
      }
      line += character
      lineWidth += characterWidth
    }
    if (line || lines.length === 0) {
      lines.push(line)
    }
    return lines
  }

  function tooltipField(label: string, value: string, wrapValue = false) {
    const key = `${label}：`
    const valueIndent = '　'.repeat(4)
    const alignedKey = `${key}${'　'.repeat(Math.max(0, 4 - Array.from(key).length))}`
    const valueLines = wrapValue ? wrapTooltipValue(value) : [value]
    return valueLines
      .map((line, index) => `${index === 0 ? alignedKey : valueIndent}${line}`)
      .join('\n')
  }

  function hasReadingBookmark(document: PdfDocumentSummary) {
    if (!document.my_state || document.my_state.current_page < 1) {
      return false
    }
    return bookOrientation(document) === 'cover_front'
      || bookPhysicalGeometry(document).spineWidth >= MIN_SPINE_WIDTH_FOR_BOOKMARK
  }

  function bookTooltip(document: PdfDocumentSummary) {
    const metadata = document.metadata
    const currentPage = document.my_state?.current_page
    const currentPageLabel = currentPage && currentPage >= 1 ? currentPage : '-'
    const pageCountLabel = metadata?.status === 'ready' && (metadata.page_count ?? 0) >= 1
      ? metadata.page_count
      : '-'
    const fields = [
      tooltipField('书名', document.display_title),
      ...(document.display_author ? [tooltipField('作者', document.display_author)] : []),
      ...(document.start_date ? [tooltipField('起始时间', document.start_date)] : []),
      tooltipField('原文件', document.title, true),
      tooltipField('页码', `${currentPageLabel}/${pageCountLabel}`),
    ]
    return fields.join('\n')
  }

  function contentDrivenBookshelfRowCount() {
    const skill = skillBookCatalog()
    const occupiedShelfIndices = [
      ...documents().map((document) => document.bookshelf_placement?.shelf_index ?? 0),
      ...libraryFolders().map((folder) => folder.shelf_index),
      ...Object.values(wallState.positions).map((position) => position.shelfIndex),
      ...linuxDoBooks().map((book) => book.bookshelf_placement.shelf_index),
      ...(showLocalSkillBook() && skill
        ? [skill.bookshelf_placement.shelf_index]
        : []),
    ]
    const maxShelfIndex = occupiedShelfIndices.length
      ? Math.max(...occupiedShelfIndices)
      : -1
    return Math.max(
      DEFAULT_BOOKSHELF_ROW_COUNT,
      maxShelfIndex + 1 + TRAILING_EMPTY_BOOKSHELF_ROW_COUNT,
    )
  }

  function buildBookshelfRows() {
    const originalOrder = new Map(documents().map((document, index) => [document.id, index]))
    const rowCount = Math.max(
      bookshelfCanvasMinRowCount,
      contentDrivenBookshelfRowCount(),
    )
    const rows = Array.from({ length: rowCount }, () => [] as PdfDocumentSummary[])
    const orderedDocuments = [...documents()].sort((left, right) => {
      const leftShelf = left.bookshelf_placement?.shelf_index ?? 0
      const rightShelf = right.bookshelf_placement?.shelf_index ?? 0
      if (leftShelf !== rightShelf) {
        return leftShelf - rightShelf
      }
      const leftPosition = left.bookshelf_placement?.position_index ?? originalOrder.get(left.id) ?? 0
      const rightPosition = right.bookshelf_placement?.position_index ?? originalOrder.get(right.id) ?? 0
      return leftPosition - rightPosition
    })
    for (const document of orderedDocuments) {
      const shelfIndex = Math.max(0, document.bookshelf_placement?.shelf_index ?? 0)
      while (rows.length <= shelfIndex) {
        rows.push([])
      }
      rows[shelfIndex].push(document)
    }
    return rows
  }

  function buildBookshelfBookGroups(row: PdfDocumentSummary[]) {
    const groups: BookshelfBookGroup[] = []
    let currentStack: BookshelfBookGroup | null = null

    for (const document of row) {
      if (bookOrientation(document) !== 'spine_horizontal') {
        currentStack = null
        groups.push({
          key: `book-${document.id}`,
          kind: 'single',
          documents: [document],
        })
        continue
      }

      if (!currentStack) {
        currentStack = {
          key: `stack-${document.id}`,
          kind: 'horizontal-stack',
          documents: [],
        }
        groups.push(currentStack)
      }
      currentStack.documents.push(document)
    }

    return groups
  }

  function closeBookContextMenu() {
    if (!bookContextMenu && !skillBookContextMenu && !linuxDoBookContextMenu) return
    bookContextMenu = null
    skillBookContextMenu = null
    linuxDoBookContextMenu = null
    invalidate()
  }

  function closeBookshelfContextMenu() {
    if (!bookshelfContextMenu) return
    bookshelfContextMenu = null
    invalidate()
  }

  function closeShelfContextMenu() {
    if (!shelfContextMenu) return
    shelfContextMenu = null
    invalidate()
  }

  function closeContextMenus() {
    closeBookContextMenu()
    closeBookshelfContextMenu()
    closeShelfContextMenu()
  }

  function openBookContextMenu(event: MouseEvent, pdfId: number) {
    event.preventDefault()
    event.stopPropagation()
    closeBookshelfContextMenu()
    closeShelfContextMenu()
    const menuWidth = 176
    const document = documents().find((item) => item.id === pdfId)
    const canDelete = document ? canDeleteBook(document) : false
    const actionCount = (selectedBookshelfIsOwned() ? 1 : 0)
      + 1 // Whole-book offline download is available to every reader.
      + (document && canEditPdfMetadata(document) ? 1 : 0)
      + (!selectedBookshelfIsOwned() && document && canCopyShelfPdf(document) ? 1 : 0)
      + (canDelete ? 1 : 0)
    const menuHeight = 8 + actionCount * 32 + (canDelete ? 9 : 0)
    bookContextMenu = {
      pdfId,
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
    }
    invalidate()
  }

  function openBookshelfContextMenu(event: MouseEvent, bookshelfId: string) {
    event.preventDefault()
    event.stopPropagation()
    closeBookContextMenu()
    closeShelfContextMenu()
    const menuWidth = 128
    const bookshelf = bookshelves().find((item) => item.id === bookshelfId)
    const menuHeight = bookshelf?.is_owned
      ? (bookshelf.book_count === 0 && bookshelf.folder_count === 0 ? 116 : 76)
      : 42
    bookshelfContextMenu = {
      bookshelfId,
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
    }
    invalidate()
  }

  function handleContextMenuKeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      closeContextMenus()
    }
  }

  function rotateBook(id: number) {
    layout.rotate({ kind: 'pdf', id })
  }

  function rotateContextBook() {
    const id = bookContextMenu?.pdfId
    closeBookContextMenu()
    if (id != null) rotateBook(id)
  }

  function rotateContextSkillBook() {
    const id = skillBookCatalog()?.asset_id
    closeBookContextMenu()
    if (id) layout.rotate({ kind: 'skill', id })
  }

  function rotateContextLinuxDoBook() {
    const id = linuxDoBookContextMenu?.bookId
    closeBookContextMenu()
    if (id) layout.rotate({ kind: 'ebook', id })
  }

  function openCopyBookDialog() {
    const id = bookContextMenu?.pdfId
    closeBookContextMenu()
    if (id != null) editor.open({ kind: 'copy-pdf', id })
  }

  function canDeleteBook(document: PdfDocumentSummary) {
    return selectedBookshelfIsOwned() && document.bookshelf_placement != null
  }

  function deleteContextBook() {
    const id = bookContextMenu?.pdfId
    closeBookContextMenu()
    if (id != null) editor.open({ kind: 'delete-pdf', id })
  }

  function openMetadataEditorFromContext() {
    const id = bookContextMenu?.pdfId
    closeBookContextMenu()
    if (id != null) editor.open({ kind: 'pdf-metadata', id })
  }

  function folderStyle(folder: LibraryFolder) {
    const automaticThickness = Math.max(folder.min_thickness_mm ?? 4, 4 + folder.member_count * 0.8)
    const thickness = folder.fixed_thickness_mm ?? automaticThickness
    return {
      '--folder-width': `${Math.max(28, Math.min(100, Math.round(thickness * 3)))}px`,
      '--folder-color': folder.color_override || '#58718a',
    }
  }

  function handleShelfContextMenu(event: MouseEvent, shelfIndex: number, row: HTMLElement) {
    event.preventDefault()
    const clickedOnBookObject = event.composedPath().some((target) => (
      target instanceof Element
        && target.matches('.book-item, .book-group, .library-folder, .bookshelf-wall-site, .book-context-menu')
    ))
    if (clickedOnBookObject || !selectedBookshelfIsOwned()) return
    event.stopPropagation()
    closeContextMenus()
    const wall = row?.querySelector<HTMLElement>('.bookshelf-wall-sites')
    const bounds = wall?.getBoundingClientRect() ?? row?.getBoundingClientRect()
    const width = bounds?.width ?? 1
    const height = bounds?.height ?? 1
    const xRatio = clampWallSiteRatio(event.clientX - (bounds?.left ?? 0), width, 64)
    const yRatio = clampWallSiteRatio(event.clientY - (bounds?.top ?? 0), height, 72)
    const menuWidth = 152
    const menuHeight = 72
    shelfContextMenu = {
      shelfIndex,
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
      xRatio,
      yRatio,
    }
    invalidate()
  }

  function createFolderFromShelfMenu() {
    const shelfIndex = shelfContextMenu?.shelfIndex
    closeContextMenus()
    if (shelfIndex == null) return
    editor.open({ kind: 'create-folder', level: shelfIndex })
  }

  function openFolder(folder: LibraryFolder) {
    editor.open({ kind: 'folder', id: folder.id })
  }

  function openFolderEditor(folder: LibraryFolder) {
    if (!selectedBookshelfIsOwned()) {
      openFolder(folder)
      return
    }
    editor.open({ kind: 'folder-settings', id: folder.id })
  }

  function handleBookClick(event: MouseEvent, document: PdfDocumentSummary) {
    event.preventDefault()
    openPdfReader(document)
  }

  function openPdfReader(document: PdfDocumentSummary) {
    void workspace.open({ kind: 'pdf', id: String(document.id), title: document.display_title || document.title, bookshelfId: selectedBookshelfId() }).catch(() => undefined)
  }

  function structuredReadingLocation(document: PdfDocumentSummary) {
    return { name: 'PdfDocumentLibrary', query: {
      id: String(document.id), bookshelf: selectedBookshelfId(), reading: 'structured', ui: '2',
    } }
  }

  const reloadBookshelves = catalogSession.reloadShelves

  const selectBookshelf = catalogSession.select

  function openContextBookReadingSettings() {
    const id = linuxDoBookContextMenu?.bookId
    closeBookContextMenu()
    if (id) editor.open({ kind: 'reading-settings', id })
  }

  function settingsContextBookshelf() {
    const id = bookshelfContextMenu?.bookshelfId
    closeBookshelfContextMenu()
    if (id) editor.open({ kind: 'shelf-settings', id })
  }

  function shareContextBookshelf() {
    const bookshelf = contextBookshelf()
    closeBookshelfContextMenu()
    if (!bookshelf?.is_owned) return
    bookshelfShareBookshelf = bookshelf
    bookshelfShareVisible = true
    invalidate()
  }

  function changeBookshelfAccess(kind: 'leave-shelf' | 'delete-shelf') {
    const id = bookshelfContextMenu?.bookshelfId
    closeBookshelfContextMenu()
    if (id) editor.open({ kind, id })
  }

  function setBookshelfScroller(element: HTMLElement | null) {
    bookshelfScrollRef = element
  }

  function galleryTitle(segments: ReturnType<typeof verticalTitleSegments>) {
    return segments.map(segment => ({ ...segment, compact: isCompactVerticalToken(segment) }))
  }

  function galleryItems(group: BookshelfBookGroup): GalleryItemModel[] {
    const { folder, linuxDoBook: ebook } = group
    if (group.kind === 'folder' && folder) return [{
      kind: 'folder', key: group.key, id: String(folder.id), name: folder.name, count: folder.member_count,
      className: 'library-folder', style: folderStyle(folder), tooltip: `${folder.name}\n${folder.member_count} 个文件`,
      onClick: () => openFolder(folder), onContext: () => openFolderEditor(folder),
    }]
    if (group.kind === 'skill-book') {
      const book = skillBookCatalog()
      return [{
        kind: 'book', key: group.key, style: skillBookSpineStyle(), tooltip: skillBookTooltip(),
        className: ['book-item skill-book-item', dynamicBookOrientationClass(book?.bookshelf_placement.orientation)].join(' '),
        dragBook: book?.is_owned ? { kind: 'skill', id: book.asset_id } : undefined,
        title: [{ text: '本地' }, { text: 'Skill', compact: true }, { text: '手册' }],
        author: bookAuthorWithYear(book?.author, book?.start_date), year: bookStartYear(book?.start_date),
        bookmarked: Boolean(skillBookReadingState()?.updated_at),
        onClick: openSkillBookReader, onContext: openSkillBookContextMenu,
      }]
    }
    if (group.kind === 'linux-do-book' && ebook) return [{
      kind: 'book', key: group.key, style: linuxDoBookSpineStyle(ebook), tooltip: linuxDoBookTooltip(ebook),
      className: ['book-item skill-book-item linux-do-book-item', dynamicBookOrientationClass(ebook.bookshelf_placement.orientation)].join(' '),
      dragBook: { kind: 'ebook', id: ebook.id },
      title: galleryTitle(verticalTitleSegments(ebook.title.replace(/\s+/g, ''))),
      author: bookAuthorWithYear(ebook.author, ebook.start_date), year: bookStartYear(ebook.start_date),
      bookmarked: Boolean(ebook.reading_state?.updated_at),
      onClick: () => openLinuxDoBookReader(ebook.id), onContext: event => openLinuxDoBookContextMenu(event, ebook.id),
    }]
    if (group.kind === 'folder' || group.kind === 'linux-do-book') return []
    return group.documents.map(document => ({
      kind: 'book', key: `book-${document.id}`, pdfId: document.id,
      style: bookSpineStyle(document), tone: spineTone(document), tooltip: bookTooltip(document),
      className: ['book-item', bookOrientationClass(document),
        bookCoverImageUrls().has(document.id) && 'has-cover-image']
        .filter(Boolean).join(' '),
      title: galleryTitle(bookSpineDisplayTitleSegments(document)), qualifier: bookSpineQualifier(document),
      author: bookAuthorWithYear(document.display_author, document.start_date), year: bookStartYear(document.start_date),
      bookmarked: hasReadingBookmark(document), dragBook: { kind: 'pdf', id: document.id },
      onClick: event => handleBookClick(event, document), onContext: event => openBookContextMenu(event, document.id),
    }))
  }

  const wallModel: () => BookshelfWallModel | undefined = () => {
    if (!selectedBookshelfIsOwned()) return undefined
    const { scope, positions, legacyPositions, expansion } = wallState
    return {
      scope, positions, legacyPositions,
      onExpanded: expansion ? width => wallSession.finishExpansion(scope, expansion, width) : undefined,
      migrate: positions => wallSession.migrate(scope, positions),
      commit: (positions, defaults) => { wallSession.commit(scope, positions, defaults) },
    }
  }

  const galleryModel: () => BookshelfGalleryModel = () => ({
    style: bookshelfGridStyle(),
    shelf: selectedBookshelfId(),
    dragEnabled: selectedBookshelfIsOwned() && workspace.getSnapshot().shelfActive,
    onDragNearEdge: growBookshelfNearPointer,
    onScroll: handleBookshelfScroll,
    onRowContext: handleShelfContextMenu,
    wall: wallModel(),
    rows: bookshelfDisplayRows().map((row, index) => ({
      index,
      groups: row.map(group => {
        const first = placementItemsForGroup(group)[0]
        return {
          key: group.key, layoutKey: first ? bookshelfLayoutKey(first) : undefined,
          position: bookshelfGroupPosition(group), stacked: group.kind === 'horizontal-stack',
          items: galleryItems(group),
        }
      }),
    })),
  })

  function catalogTab(bookshelf: PdfLibraryBookshelf, shared = false) {
    return {
      id: bookshelf.id,
      title: shared ? `${bookshelf.owner_username}/${bookshelf.name}` : bookshelf.name,
      tooltip: shared
        ? `${bookshelf.owner_username} 分享的“${bookshelf.name}”（${bookshelf.book_count} 本）`
        : `${bookshelf.name}（${bookshelf.book_count} 本）`,
      active: bookshelf.id === selectedBookshelfId(),
      onSelect: () => selectBookshelf(bookshelf.id),
      onContext: (event: MouseEvent) => openBookshelfContextMenu(event, bookshelf.id),
    }
  }

  const buildCatalogBody: () => BookshelfCatalogModel['body'] = () => {
    if (viewMode === 'structured') return {
      kind: 'structured', loading: loading(),
      links: filteredDocuments().map(document => {
        const target = structuredReadingLocation(document)
        return {
          key: String(document.id), title: document.display_title || document.title, author: document.display_author,
          href: resolve(readerLocationHref(target)), onOpen: () => { push(readerLocationHref(target)) },
        }
      }),
    }
    if (viewMode === 'bookshelf' && selectedBookshelfId()) {
      return { kind: 'gallery', gallery: galleryModel(), setScroller: setBookshelfScroller }
    }
    if (!hasVisibleLibraryItems()) return {
      kind: 'empty', description: loading() || Object.keys(catalogState.failures).length ? ''
        : documents().length || skillBookCatalog() ? '没有匹配的图书' : '暂无藏书',
    }
    const rows: Extract<BookshelfCatalogModel['body'], { kind: 'list' }>['rows'] = filteredLinuxDoBooks().map(book => ({
      key: `ebook-${book.id}`, title: book.title,
      role: selectedBookshelfIsOwned() ? '可管理' : '只读', location: '-', size: '-', updated: formatDateTime(book.updated_at),
      onOpen: () => openLinuxDoBookReader(book.id),
      onContext: event => openLinuxDoBookContextMenu(event, book.id),
    }))
    const skill = skillBookCatalog()
    const state = skillBookReadingState()
    if (showLocalSkillBook() && skill) rows.push({
      key: 'local-skill-book', title: skill.title, role: accessRoleLabel(skill.access_role),
      location: state?.updated_at ? `第 ${state.current_page} 页` : '-', size: '-', updated: formatDateTime(skill.updated_at),
      onOpen: openSkillBookReader, onContext: openSkillBookContextMenu,
    })
    for (const book of filteredDocuments()) rows.push({
      key: `pdf-${book.id}`, title: book.display_title, tooltip: book.source_absolute_path || book.title, href: resolvePdfHref(book.id),
      role: accessRoleLabel(book.access?.role), location: formatCurrentPage(book), size: formatFileSize(book.size_bytes),
      updated: formatDateTime(book.updated_at), onOpen: event => handleBookClick(event, book),
      onContext: event => openBookContextMenu(event, book.id),
    })
    return { kind: 'list', rows }
  }

  const catalogMenus: () => ShelfMenu[] = () => {
    const menus: ShelfMenu[] = []
    const add = (key: string, point: { x: number; y: number }, actions: ShelfMenu['actions']) => {
      menus.push({ key, x: point.x, y: point.y, actions })
    }
    const bookshelfMenu = bookshelfContextMenu
    const bookshelf = contextBookshelf()
    if (bookshelfMenu) {
      const actions: ShelfMenu['actions'] = bookshelf?.is_owned
        ? [{ label: '书柜设置', run: settingsContextBookshelf }, { label: '分享', run: shareContextBookshelf }]
        : [{ label: '退出共享', run: () => changeBookshelfAccess('leave-shelf') }]
      if (bookshelf?.is_owned && bookshelf.book_count === 0 && bookshelf.folder_count === 0) {
        actions.push({ label: '删除书柜', run: () => changeBookshelfAccess('delete-shelf'), danger: true, separated: true })
      }
      add('bookshelf', bookshelfMenu, actions)
    }
    const shelfMenu = shelfContextMenu
    if (shelfMenu) add('shelf', shelfMenu, [
      { label: '新建文件夹', run: createFolderFromShelfMenu }, { label: '新建网站链接', run: openNewWallSiteEditor },
    ])
    const skill = skillBookCatalog()
    const skillMenu = skillBookContextMenu
    if (skillMenu && skill) {
      const bookshelfId = selectedBookshelfId()
      const actions: ShelfMenu['actions'] = [{
        label: '下载供离线阅读', run: () => openOfflineDownload({ kind: 'skill', id: skill.asset_id, bookshelfId }),
      }]
      if (skill.is_owned) actions.push(
        { label: '编辑元数据', run: openSkillBookMetadataEditor }, { label: '旋转', run: rotateContextSkillBook },
        { label: '删除图书', run: deleteContextSkillBook, danger: true, separated: true },
      )
      add('skill', skillMenu, actions)
    }
    const ebookMenu = linuxDoBookContextMenu
    const owned = selectedBookshelfIsOwned()
    if (ebookMenu) {
      const actions: ShelfMenu['actions'] = [
        { label: '下载供离线阅读', run: () => openOfflineDownload({ kind: 'ebook', id: ebookMenu.bookId }) },
      ]
      if (owned) actions.push(
        { label: '编辑元数据', run: openLinuxDoBookMetadataEditor },
        { label: '阅读方式', run: openContextBookReadingSettings }, { label: '旋转', run: rotateContextLinuxDoBook },
        { label: '删除图书', run: deleteContextLinuxDoBook, danger: true, separated: true },
      )
      add('ebook', ebookMenu, actions)
    }
    const pdfMenu = bookContextMenu
    if (pdfMenu) {
      const pdf = documents().find(book => book.id === pdfMenu.pdfId)
      const actions: ShelfMenu['actions'] = [{
        label: '下载供离线阅读', run: () => openOfflineDownload({ kind: 'pdf', id: String(pdfMenu.pdfId) }),
      }]
      if (!owned && pdf && canCopyShelfPdf(pdf)) actions.push({ label: '复制到我的书柜', run: openCopyBookDialog })
      if (pdf && canEditPdfMetadata(pdf)) actions.push({ label: '编辑元数据', run: openMetadataEditorFromContext })
      if (owned) actions.push({ label: '旋转', run: rotateContextBook })
      if (pdf && canDeleteBook(pdf)) actions.push({ label: '删除图书', run: deleteContextBook, danger: true, separated: true })
      add('pdf', pdfMenu, actions)
    }
    return menus
  }

  const catalogDialogs: () => BookshelfDialogModel[] = () => {
    if (!workspace.getSnapshot().shelfActive) return []
    const dialogs: BookshelfDialogModel[] = []
    const target = offlineDownloadTarget
    if (offlineDownloadVisible && target) dialogs.push({
      kind: 'offline', target, onClose: () => { offlineDownloadVisible = false; invalidate() },
    })
    const shareShelf = bookshelfShareBookshelf
    if (bookshelfShareVisible && shareShelf?.is_owned) dialogs.push({
      kind: 'shelf-share', shelf: shareShelf, onClose: () => { bookshelfShareVisible = false; invalidate() },
      onSaved: () => { bookshelfShareVisible = false; invalidate(); notify('info', '书柜分享已更新') },
    })
    return dialogs
  }

  let cachedBody: { input: unknown[]; value: BookshelfCatalogModel['body'] } | undefined
  function catalogBody() {
    const input = [catalogState, wallState, searchText, viewMode, bookshelfCanvasMinRowCount, workspace.getSnapshot().shelfActive]
    if (cachedBody && input.every((value, i) => value === cachedBody?.input[i])) return cachedBody.value
    const value = buildCatalogBody()
    cachedBody = { input, value }
    return value
  }

  const catalogModel: () => BookshelfCatalogModel = () => ({
    mode: viewMode, search: searchText,
    owned: ownedBookshelves().map(bookshelf => catalogTab(bookshelf)),
    shared: sharedBookshelves().map(bookshelf => catalogTab(bookshelf, true)),
    menus: catalogMenus(), dialogs: catalogDialogs(), editor, body: catalogBody(),
    importer, layout, sites,
    wallScope: workspace.getSnapshot().shelfActive && selectedBookshelfIsOwned() ? wallState.scope : null,
    selection: { id: selectedBookshelfId(), name: selectedBookshelf()?.name ?? '', writable: selectedBookshelfIsOwned() },
    pending: catalogState.loadingShelves ? '正在读取书柜…'
      : catalogState.loadingContents ? '正在读取藏书…' : undefined,
    failedCollections: failedBookshelfCollections(catalogState.failures),
    onRetry: catalogSession.refreshFailed,
    onSearch: search => {
      searchText = search
      syncRows()
      invalidate()
    },
    onSetMode: setViewMode,
    onImportDragNearEdge: growBookshelfNearPointer,
  })

  let scope: string | undefined
  function dismissOverlays() {
    editor.dismiss()
    importer.clearNotice()
    layout.clearNotice()
    offlineDownloadVisible = false
    bookshelfShareVisible = false
    sites.dismiss()
    closeContextMenus()
  }

  function syncScope() {
    const next = JSON.stringify([currentUserId(), account.getGeneration(), selectedBookshelfId()])
    if (next === scope) return
    scope = next
    dismissOverlays()
    bookshelfHorizontalExpansionAllowedAt = 0
    bookshelfVerticalExpansionAllowedAt = 0
    bookshelfCanvasMinRowCount = DEFAULT_BOOKSHELF_ROW_COUNT
    bookshelfScrollRef?.scrollTo({ left: 0, top: 0 })
    wallSession.sync()
  }

  let contentRows = bookshelfContentRowCount()
  function syncRows() {
    const count = bookshelfContentRowCount()
    if (count === contentRows) return
    contentRows = count
    bookshelfCanvasMinRowCount = Math.min(bookshelfCanvasMinRowCount, count)
  }

  const stopCatalog = catalogSession.subscribe(() => {
    const previous = linuxDoBooks()
    catalogState = catalogSession.getSnapshot()
    syncScope()
    syncRows()
    if (previous !== linuxDoBooks()) syncRuanyfWeeklyCommonSiteUrl()
    invalidate()
  })
  const stopWall = wallSession.subscribe(() => {
    wallState = wallSession.getSnapshot()
    syncRows()
    invalidate()
  })
  const stopAccount = account.subscribe(() => {
    syncScope()
    invalidate()
  })
  let active = workspace.getSnapshot().shelfActive
  const stopWorkspace = workspace.subscribe(() => {
    const next = workspace.getSnapshot().shelfActive
    if (active === next) return
    active = next
    if (!active) dismissOverlays()
    invalidate()
  })

  syncScope()
  restoreViewMode()
  loadBookshelfWallSites()
  window.addEventListener('storage', handleCommonSitesStorage)
  window.addEventListener('pointerdown', closeContextMenus)
  window.addEventListener('keydown', handleContextMenuKeydown)
  void reloadBookshelves().catch(error => { console.warn('Failed to initialize PDF library:', error) })

  return {
    getSnapshot: () => snapshot ??= catalogModel(),
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    dispose() {
      disposed = true
      listeners.clear()
      stopWorkspace()
      stopAccount()
      stopCatalog()
      stopWall()
      wallSession.dispose()
      importer.dispose()
      layout.dispose()
      editor.dispose()
      catalogSession.dispose()
      sites.dispose()
      window.removeEventListener('pointerdown', closeContextMenus)
      window.removeEventListener('keydown', handleContextMenuKeydown)
      window.removeEventListener('storage', handleCommonSitesStorage)
    },
  }
}
