<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { BookshelfCatalogHost } from './BookshelfCatalogHost'
import type { BookshelfCatalogModel, BookshelfViewMode as PdfViewMode, ShelfMenu } from './BookshelfCatalog'
import type { BookshelfGalleryModel, GalleryItemModel } from './BookshelfGallery'
import { ElMessage, ElMessageBox } from 'element-plus'

import {
  createPdfBookshelf,
  createLibraryFolder,
  copyPdfToOwnLibrary,
  deletePdfDocument,
  deletePdfBookshelf,
  deleteLibraryFolder,
  fetchLibraryFolders,
  fetchPdfBookshelves,
  fetchPdfDocuments,
  fetchPdfPagePreview,
  leaveSharedPdfBookshelf,
  movePdfToBookshelf,
  movePdfToLibraryFolder,
  removePdfDocumentFromMyLibrary,
  updatePdfBookshelf,
  uploadPdfDocument,
  updatePdfBookshelfLayout,
  updateLibraryBookshelfLayout,
  updatePdfDocumentMetadata,
  updateLibraryFolder,
  type PdfBookshelfOrientation,
  type PdfBookshelfPlacement,
  type PdfDocumentSummary,
  type PdfLibraryBookshelf,
  type LibraryFolder,
  type LibraryBookshelfLayoutItem,
  type PdfResourceRole,
} from '@/api/pdfDocuments'
import { useUserStore } from '@/store/userStore'
import type { ArticleReadingMode, ArticleReadingModeOverride, BookshelfDialogModel, FolderSettings, ShelfSettings } from './BookshelfDialogs'
import type { BookMetadataValues, PdfMetadataValues } from './BookshelfMetadataDialogs'
import type { OfflineDownloadTarget } from '@/features/reader/offline/download'
const offlineDownloadVisible = ref(false)
const offlineDownloadTarget = ref<OfflineDownloadTarget | null>(null)
function openOfflineDownload(target: OfflineDownloadTarget) {
  closeContextMenus()
  offlineDownloadTarget.value = target
  offlineDownloadVisible.value = true
}
import {
  deleteLocalSkillBook,
  fetchLocalSkillBookCatalog,
  fetchLocalSkillBookReadingState,
  updateLocalSkillBookMetadata,
  updateLocalSkillBookPlacement,
  type SkillBookCatalog,
  type SkillBookReadingState,
} from '@/api/skillBooks'
import { readerLocation } from './bookReaderRoute'
import { readerFileTitle } from './readerFileTitle'
import { libraryReaderThemeClass } from '@/features/reader/readerTheme'
import { useReaderWorkspace } from './useReaderWorkspace'
const readerWorkspace = useReaderWorkspace()
import {
  deleteLinuxDoBook,
  fetchLinuxDoBooks,
  uploadElectronicBook,
  updateLinuxDoBookMetadata,
  updateLinuxDoBookPlacement,
  type LinuxDoBookReadingState,
  type LinuxDoBookSummary,
} from '@/api/linuxDoBooks'
import {
  loadCommonSiteLogoBlob,
  loadCommonSites,
  saveCommonSites,
  type CommonSite,
} from './commonSites'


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

interface ExternalPdfDropTarget {
  shelfIndex: number
  beforePdfId: number | null
}

interface WallSitePosition {
  shelfIndex: number
  xRatio: number
  yRatio: number
}

interface LegacyWallSitePosition {
  x: number
  y: number
}

interface WallSiteMarquee {
  shelfIndex: number
  startX: number
  startY: number
  currentX: number
  currentY: number
  active: boolean
}

const PDF_LIBRARY_VIEW_MODE_KEY = 'codeyun.pdf-library.view-mode'
const PDF_LIBRARY_BOOKSHELF_KEY_PREFIX = 'codeyun.pdf-library.bookshelf'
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
const BOOK_ORIENTATION_CYCLE: PdfBookshelfOrientation[] = [
  'spine_vertical',
  'spine_horizontal',
  'cover_front',
]

const router = useRouter()
const userStore = useUserStore()

const loading = ref(true)
const bookshelves = ref<PdfLibraryBookshelf[]>([])
const ownedBookshelves = computed(() => bookshelves.value.filter((bookshelf) => bookshelf.is_owned))
const sharedBookshelves = computed(() => bookshelves.value.filter((bookshelf) => !bookshelf.is_owned))
const selectedBookshelfId = ref('')
const bookshelfScrollRef = ref<HTMLElement | null>(null)
const bookshelfCanvasMinWidth = ref(0)
const bookshelfCanvasMinRowCount = ref(DEFAULT_BOOKSHELF_ROW_COUNT)
const documents = ref<PdfDocumentSummary[]>([])
const searchText = ref('')
const viewMode = ref<PdfViewMode>('bookshelf')
const draggingPdfId = ref<number | null>(null)
const draggingSkillBook = ref(false)
const draggingLinuxDoBookId = ref<string | null>(null)
const dragOverPdfId = ref<number | null>(null)
const dragOverShelfIndex = ref<number | null>(null)
const dragOverPlacementKey = ref<string | null>(null)
const bookDragOffsetX = ref(0)
const bookDragOffsetY = ref(0)
const externalFileDragActive = ref(false)
const externalPdfDropTarget = ref<ExternalPdfDropTarget | null>(null)
const commonSites = ref<CommonSite[]>([])
const commonSiteIconUrls = ref<Record<string, string>>({})
const wallSitePositions = ref<Record<string, WallSitePosition>>({})
const legacyWallSitePositions = ref<Record<string, LegacyWallSitePosition>>({})
const draggingWallSiteId = ref<string | null>(null)
const selectedWallSiteIds = ref<string[]>([])
const wallSiteMarquee = ref<WallSiteMarquee | null>(null)
const wallSiteEditorVisible = ref(false)
const wallSiteEditorId = ref<string | null>(null)
const wallSiteInitial = ref<Omit<CommonSite, 'id'>>({ title: '', url: '' })
const wallSiteEditorPlacement = ref<WallSitePosition | null>(null)
const importingDroppedPdfs = ref(false)
let wallSitePressTimer: ReturnType<typeof setTimeout> | null = null
let pendingWallSiteId: string | null = null
let wallSitePointerStartX = 0
let wallSitePointerStartY = 0
let suppressWallSiteClickId: string | null = null
let bookshelfHorizontalExpansionPending = false
let bookshelfHorizontalExpansionAllowedAt = 0
let bookshelfVerticalExpansionAllowedAt = 0
const bookContextMenu = ref<BookContextMenuState | null>(null)
const skillBookContextMenu = ref<SkillBookContextMenuState | null>(null)
const linuxDoBookContextMenu = ref<LinuxDoBookContextMenuState | null>(null)
const bookshelfContextMenu = ref<BookshelfContextMenuState | null>(null)
const shelfContextMenu = ref<ShelfContextMenuState | null>(null)
const metadataEditorVisible = ref(false)
const metadataEditorSaving = ref(false)
const metadataEditorPdfId = ref<number | null>(null)
const deleteBookDialogVisible = ref(false)
const deleteBookDialogDocument = ref<PdfDocumentSummary | null>(null)
const deleteBookDialogBookshelfName = ref('')
const deleteBookDialogSaving = ref(false)
const libraryFolders = ref<LibraryFolder[]>([])
const folderEditorVisible = ref(false)
const folderEditorSaving = ref(false)
const editingFolder = ref<LibraryFolder | null>(null)
const folderContentsVisible = ref(false)
const folderRemovalPending = ref(false)
const dialogErrors = ref<Partial<Record<BookshelfDialogModel['kind'], string>>>({})
// 切到正文后，书架保留浏览状态，但不能留下传送到 body 的菜单或资料夹弹窗。
watch(() => readerWorkspace.shelfActive, active => {
  if (active) return
  folderContentsVisible.value = false
  folderEditorVisible.value = false
  offlineDownloadVisible.value = false
  deleteBookDialogVisible.value = false
  copyBookVisible.value = false
  bookshelfSettingsVisible.value = false
  bookReadingSettingsVisible.value = false
  bookshelfShareVisible.value = false
  wallSiteEditorVisible.value = false
  metadataEditorVisible.value = false
  skillBookMetadataVisible.value = false
  linuxDoBookMetadataVisible.value = false
  closeContextMenus()
})
const openedFolder = ref<LibraryFolder | null>(null)
const copyBookVisible = ref(false)
const copyBookSaving = ref(false)
const copyBookPdfId = ref<number | null>(null)
const skillBookCatalog = ref<SkillBookCatalog | null>(null)
const skillBookReadingState = ref<SkillBookReadingState | null>(null)
const skillBookMetadataVisible = ref(false)
const skillBookMetadataSaving = ref(false)
const linuxDoBooks = ref<LinuxDoBookSummary[]>([])
const selectedLinuxDoBookId = ref('')
const linuxDoBookMetadataVisible = ref(false)
const linuxDoBookMetadataSaving = ref(false)
const linuxDoBookMetadataId = ref('')
const bookshelfShareVisible = ref(false)
const bookshelfShareBookshelf = ref<PdfLibraryBookshelf | null>(null)
const bookshelfSettingsVisible = ref(false)
const bookshelfSettingsSaving = ref(false)
const bookshelfSettingsId = ref('')
const bookReadingSettingsVisible = ref(false)
const bookReadingSettingsSaving = ref(false)
const bookReadingSettingsBookId = ref('')
const bookCoverImageUrls = ref(new Map<number, string>())
let titleRefreshTimer: ReturnType<typeof setTimeout> | null = null
let layoutSaveQueue = Promise.resolve()
let pointerDragPdfId: number | null = null
let pointerDragSkillBook = false
let pointerDragLinuxDoBookId: string | null = null
let pointerStartX = 0
let pointerStartY = 0
let pointerMoved = false
let suppressNextBookClick = false
let externalFileDragDepth = 0
let documentReloadSequence = 0
const loadingBookCoverIds = new Set<number>()

const currentUserId = computed(() => userStore.user?.id ?? null)
const selectedBookshelf = computed(() => bookshelves.value.find(
  (bookshelf) => bookshelf.id === selectedBookshelfId.value,
) ?? null)
const selectedBookshelfIsOwned = computed(() => selectedBookshelf.value?.is_owned !== false)
const contextBookshelf = computed(() => bookshelves.value.find(
  (bookshelf) => bookshelf.id === bookshelfContextMenu.value?.bookshelfId,
) ?? null)
const normalizedSearchText = computed(() => searchText.value.trim().toLowerCase())

const filteredDocuments = computed(() => {
  const query = normalizedSearchText.value
  return documents.value.filter((document) => {
    if (!query) {
      return true
    }
    return document.display_title.toLowerCase().includes(query)
      || document.title.toLowerCase().includes(query)
      || String(document.id).includes(query)
      || document.source_device_id.toLowerCase().includes(query)
      || document.source_absolute_path.toLowerCase().includes(query)
      || accessRoleLabel(document.access?.role).toLowerCase().includes(query)
  })
})

const showLocalSkillBook = computed(() => {
  const catalog = skillBookCatalog.value
  if (!catalog) {
    return false
  }
  const query = normalizedSearchText.value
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
})
const filteredLinuxDoBooks = computed(() => {
  const query = normalizedSearchText.value
  return linuxDoBooks.value.filter((book) => !query
    || `${book.title}\n${book.author}`.toLowerCase().includes(query))
})
const hasVisibleLibraryItems = computed(() => (
  showLocalSkillBook.value || filteredDocuments.value.length > 0 || filteredLinuxDoBooks.value.length > 0
))
const selectedReaderBook = computed(() => linuxDoBooks.value.find(
  book => book.id === selectedLinuxDoBookId.value,
))
const selectedReaderMode = computed<ArticleReadingMode>(() => (
  selectedReaderBook.value?.bookshelf_placement.article_reading_mode
  ?? selectedBookshelf.value?.article_reading_mode
  ?? 'scroll'
))
const skillBookSpineStyle = computed(() => {
  const catalog = skillBookCatalog.value
  const pages = catalog?.estimated_page_count ?? 1
  const currentPage = Math.min(pages, Math.max(1, skillBookReadingState.value?.current_page ?? 1))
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
    dragX: draggingSkillBook.value ? bookDragOffsetX.value : 0,
    dragY: draggingSkillBook.value ? bookDragOffsetY.value : 0,
    readingProgress,
  })
})

const filteredDocumentIds = computed(() => new Set(filteredDocuments.value
  .filter((document) => !document.bookshelf_placement?.folder_id)
  .map((document) => document.id)))
const foldersByShelf = computed(() => {
  const result = new Map<number, LibraryFolder[]>()
  for (const folder of libraryFolders.value) {
    const row = result.get(folder.shelf_index) ?? []
    row.push(folder)
    result.set(folder.shelf_index, row)
  }
  for (const row of result.values()) row.sort((left, right) => left.position_index - right.position_index)
  return result
})
const openedFolderDocuments = computed(() => openedFolder.value
  ? filteredDocuments.value.filter((document) => document.bookshelf_placement?.folder_id === openedFolder.value?.id)
  : [])
const bookshelfRows = computed(() => {
  return buildBookshelfRows().map((row) => row.filter((document) => filteredDocumentIds.value.has(document.id)))
})
const bookshelfContentRowCount = computed(() => contentDrivenBookshelfRowCount())
const bookshelfGridStyle = computed(() => ({
  '--bookshelf-canvas-min-width': `${bookshelfCanvasMinWidth.value}px`,
}))

watch(bookshelfContentRowCount, (rowCount) => {
  bookshelfCanvasMinRowCount.value = Math.min(bookshelfCanvasMinRowCount.value, rowCount)
})

function bookshelfGroupPosition(group: BookshelfBookGroup) {
  if (group.kind === 'folder') return group.folder?.position_index ?? Number.MAX_SAFE_INTEGER
  if (group.kind === 'linux-do-book') {
    return group.linuxDoBook?.bookshelf_placement.position_index ?? Number.MAX_SAFE_INTEGER
  }
  if (group.kind === 'skill-book') {
    return skillBookCatalog.value?.bookshelf_placement.position_index ?? Number.MAX_SAFE_INTEGER
  }
  return group.documents[0]?.bookshelf_placement?.position_index ?? Number.MAX_SAFE_INTEGER
}

function bookshelfGroupContainsPlacementKey(group: BookshelfBookGroup, placementKey: string | null) {
  if (!placementKey) {
    return false
  }
  return group.key === placementKey
    || group.documents.some((document) => `book-${document.id}` === placementKey)
}

const bookshelfDisplayRows = computed(() => bookshelfRows.value.map((row, shelfIndex) => {
  const groups = buildBookshelfBookGroups(row)
  for (const folder of foldersByShelf.value.get(shelfIndex) ?? []) {
    const folderInsertionIndex = groups.findIndex((group) => bookshelfGroupPosition(group) >= folder.position_index)
    groups.splice(folderInsertionIndex < 0 ? groups.length : folderInsertionIndex, 0, {
      key: `folder-${folder.id}`,
      kind: 'folder',
      documents: [],
      folder,
    })
  }
  for (const book of filteredLinuxDoBooks.value.filter((item) => (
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
  const placement = skillBookCatalog.value?.bookshelf_placement
  if (!showLocalSkillBook.value || !placement || placement.folder_id || placement.shelf_index !== shelfIndex) {
    return groups
  }
  const insertionIndex = groups.findIndex((group) => bookshelfGroupPosition(group) >= placement.position_index)
  groups.splice(insertionIndex < 0 ? groups.length : insertionIndex, 0, {
    key: `skill-book-${skillBookCatalog.value?.id ?? 'local'}`,
    kind: 'skill-book',
    documents: [],
  })
  return groups
}))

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
  if (group.kind === 'skill-book' && skillBookCatalog.value) {
    return [{
      key: group.key,
      resource_type: 'book_asset',
      resource_id: skillBookCatalog.value.asset_id,
      shelf_index: skillBookCatalog.value.bookshelf_placement.shelf_index,
      position_index: skillBookCatalog.value.bookshelf_placement.position_index,
      skillBook: skillBookCatalog.value,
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

function buildUnifiedLibraryLayoutRows() {
  return bookshelfDisplayRows.value.map((groups) => groups.flatMap(placementItemsForGroup))
}

function applyUnifiedLibraryLayoutRows(rows: BookshelfPlacementItem[][]) {
  const items: LibraryBookshelfLayoutItem[] = []
  for (const [shelfIndex, row] of rows.entries()) {
    for (const [positionIndex, item] of row.entries()) {
      item.shelf_index = shelfIndex
      item.position_index = positionIndex
      items.push({
        resource_type: item.resource_type,
        resource_id: item.resource_id,
        shelf_index: shelfIndex,
        position_index: positionIndex,
      })
      if (item.document?.bookshelf_placement) {
        item.document.bookshelf_placement = {
          ...item.document.bookshelf_placement,
          shelf_index: shelfIndex,
          position_index: positionIndex,
          folder_id: null,
        }
      } else if (item.linuxDoBook) {
        item.linuxDoBook.bookshelf_placement = {
          ...item.linuxDoBook.bookshelf_placement,
          shelf_index: shelfIndex,
          position_index: positionIndex,
          folder_id: null,
        }
      } else if (item.skillBook) {
        item.skillBook.bookshelf_placement = {
          ...item.skillBook.bookshelf_placement,
          shelf_index: shelfIndex,
          position_index: positionIndex,
          folder_id: null,
        }
      } else if (item.folder) {
        item.folder.shelf_index = shelfIndex
        item.folder.position_index = positionIndex
      }
    }
  }
  documents.value = [...documents.value]
  linuxDoBooks.value = [...linuxDoBooks.value]
  if (skillBookCatalog.value) skillBookCatalog.value = { ...skillBookCatalog.value }
  libraryFolders.value = [...libraryFolders.value]
  queueUnifiedLibraryLayoutSave(items)
}
const externalDropShelfLabel = computed(() => externalPdfDropTarget.value == null
  ? `书柜“${selectedBookshelf.value?.name ?? ''}”`
  : `书柜“${selectedBookshelf.value?.name ?? ''}”第 ${externalPdfDropTarget.value.shelfIndex + 1} 栏`)

function loadBookshelfWallSites() {
  commonSites.value = loadCommonSites()
  syncRuanyfWeeklyCommonSiteUrl()
  void loadCommonSiteIcons()
}

function syncRuanyfWeeklyCommonSiteUrl(books: LinuxDoBookSummary[] = linuxDoBooks.value) {
  const weeklyBook = books.find((book) => book.id.startsWith('ruanyf-weekly:'))
  const latestIssue = Number(weeklyBook?.latest_issue)
  if (!weeklyBook || !Number.isInteger(latestIssue) || latestIssue < 1) return
  const latestUrl = `https://github.com/ruanyf/weekly/blob/master/docs/issue-${latestIssue}.md`
  let site = commonSites.value.find((item) => item.id === 'ruanyf-weekly-latest')
  let siteChanged = false
  if (!site) {
    site = {
      id: 'ruanyf-weekly-latest',
      title: 'Weekly',
      url: latestUrl,
      description: '科技爱好者周刊最新一期',
      logo_size: 46,
    }
    commonSites.value = [...commonSites.value, site]
    siteChanged = true
  } else if (site.url !== latestUrl) {
    site.url = latestUrl
    commonSites.value = [...commonSites.value]
    siteChanged = true
  }
  if (siteChanged) {
    saveCommonSites(commonSites.value)
    void loadCommonSiteIcon(site).catch((error) => {
      console.warn(`Failed to load weekly logo for ${site.url}:`, error)
    })
  }
  const existingPosition = wallSitePositions.value[site.id]
  const autoPlacementKey = weeklyCommonSiteAutoPlacementStorageKey()
  if (
    selectedBookshelfIsOwned.value
    && (!existingPosition || localStorage.getItem(autoPlacementKey) !== '1')
  ) {
    wallSitePositions.value = {
      ...wallSitePositions.value,
      [site.id]: {
        shelfIndex: Math.max(0, weeklyBook.bookshelf_placement.shelf_index),
        xRatio: existingPosition?.xRatio ?? 0.5,
        yRatio: existingPosition?.yRatio ?? 0.28,
      },
    }
    saveWallSitePositions()
    localStorage.setItem(autoPlacementKey, '1')
  }
}

function setCommonSiteIconBlob(siteId: string, blob: Blob) {
  const previousUrl = commonSiteIconUrls.value[siteId]
  const nextUrl = URL.createObjectURL(blob)
  commonSiteIconUrls.value = { ...commonSiteIconUrls.value, [siteId]: nextUrl }
  if (previousUrl) URL.revokeObjectURL(previousUrl)
}

function removeCommonSiteIcon(siteId: string) {
  const previousUrl = commonSiteIconUrls.value[siteId]
  if (previousUrl) URL.revokeObjectURL(previousUrl)
  const nextUrls = { ...commonSiteIconUrls.value }
  delete nextUrls[siteId]
  commonSiteIconUrls.value = nextUrls
}

async function loadCommonSiteIcon(site: CommonSite, refresh = false) {
  const requestedUrl = site.url
  const blob = await loadCommonSiteLogoBlob(requestedUrl, { refresh })
  const currentSite = commonSites.value.find((item) => item.id === site.id)
  if (!currentSite || currentSite.url !== requestedUrl) return
  setCommonSiteIconBlob(site.id, blob)
}

async function loadCommonSiteIcons() {
  await Promise.all(commonSites.value.map(async (site) => {
    try {
      await loadCommonSiteIcon(site)
    } catch (error) {
      console.warn(`Failed to load cached logo for ${site.url}:`, error)
    }
  }))
}

function releaseCommonSiteIconUrls() {
  Object.values(commonSiteIconUrls.value).forEach((url) => URL.revokeObjectURL(url))
  commonSiteIconUrls.value = {}
}

function wallSitePositionStorageKey() {
  return `codeyun.pdf-library.wall-sites.${currentUserId.value ?? 'anonymous'}.${selectedBookshelfId.value || 'none'}`
}

function weeklyCommonSiteAutoPlacementStorageKey() {
  return `${wallSitePositionStorageKey()}.ruanyf-weekly-auto-placement.v1`
}

function bookshelfCanvasExtentStorageKey() {
  return `${PDF_LIBRARY_BOOKSHELF_KEY_PREFIX}.canvas.v2.${currentUserId.value ?? 'anonymous'}.${selectedBookshelfId.value || 'none'}`
}

function loadBookshelfCanvasExtent() {
  bookshelfHorizontalExpansionAllowedAt = 0
  bookshelfVerticalExpansionAllowedAt = 0
  bookshelfCanvasMinWidth.value = 0
  bookshelfCanvasMinRowCount.value = DEFAULT_BOOKSHELF_ROW_COUNT
  try {
    const parsed = JSON.parse(localStorage.getItem(bookshelfCanvasExtentStorageKey()) ?? '{}') as Record<string, unknown>
    const minWidth = Number(parsed.minWidth)
    if (Number.isFinite(minWidth) && minWidth > 0) {
      bookshelfCanvasMinWidth.value = Math.floor(minWidth)
    }
  } catch {
    // Invalid UI extent preferences can safely fall back to the content-driven canvas.
  }
}

function saveBookshelfCanvasExtent() {
  localStorage.setItem(bookshelfCanvasExtentStorageKey(), JSON.stringify({
    minWidth: bookshelfCanvasMinWidth.value,
  }))
}

function extendBookshelfDownward() {
  const now = Date.now()
  if (now < bookshelfVerticalExpansionAllowedAt) return
  bookshelfVerticalExpansionAllowedAt = now + BOOKSHELF_EXPANSION_COOLDOWN_MS
  bookshelfCanvasMinRowCount.value = Math.max(
    bookshelfCanvasMinRowCount.value + BOOKSHELF_ROW_GROWTH_COUNT,
    bookshelfDisplayRows.value.length + BOOKSHELF_ROW_GROWTH_COUNT,
  )
}

function extendBookshelfRightward(scroller: HTMLElement) {
  const now = Date.now()
  if (bookshelfHorizontalExpansionPending || now < bookshelfHorizontalExpansionAllowedAt) return
  bookshelfHorizontalExpansionAllowedAt = now + BOOKSHELF_EXPANSION_COOLDOWN_MS
  bookshelfHorizontalExpansionPending = true
  const previousLayerWidth = document.querySelector<HTMLElement>('.bookshelf-wall-sites')?.offsetWidth ?? 0
  const growth = Math.max(BOOKSHELF_HORIZONTAL_GROWTH_MIN, Math.round(scroller.clientWidth * 0.75))
  bookshelfCanvasMinWidth.value = Math.max(bookshelfCanvasMinWidth.value, scroller.scrollWidth) + growth
  saveBookshelfCanvasExtent()
  void nextTick(() => {
    const nextLayerWidth = document.querySelector<HTMLElement>('.bookshelf-wall-sites')?.offsetWidth ?? 0
    if (previousLayerWidth > 0 && nextLayerWidth > previousLayerWidth) {
      const ratio = previousLayerWidth / nextLayerWidth
      const positions = { ...wallSitePositions.value }
      Object.entries(positions).forEach(([id, position]) => {
        positions[id] = { ...position, xRatio: position.xRatio * ratio }
      })
      wallSitePositions.value = positions
      saveWallSitePositions()
    }
    bookshelfHorizontalExpansionPending = false
  })
}

function handleBookshelfScroll(scroller: HTMLElement) {
  closeBookContextMenu()
  const remainingBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
  if (scroller.scrollHeight > scroller.clientHeight && remainingBottom <= BOOKSHELF_EDGE_THRESHOLD) {
    extendBookshelfDownward()
  } else if (
    scroller.scrollTop <= BOOKSHELF_EDGE_THRESHOLD
    && draggingPdfId.value == null
    && draggingLinuxDoBookId.value == null
    && !draggingSkillBook.value
    && !externalFileDragActive.value
  ) {
    bookshelfCanvasMinRowCount.value = bookshelfContentRowCount.value
  }
  const remainingRight = scroller.scrollWidth - scroller.scrollLeft - scroller.clientWidth
  if (scroller.scrollWidth > scroller.clientWidth && remainingRight <= BOOKSHELF_EDGE_THRESHOLD) {
    extendBookshelfRightward(scroller)
  }
}

function growBookshelfNearPointer(event: Pick<PointerEvent | DragEvent, 'clientX' | 'clientY'>) {
  const scroller = bookshelfScrollRef.value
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

function loadWallSitePositions() {
  const positions: Record<string, WallSitePosition> = {}
  const legacyPositions: Record<string, LegacyWallSitePosition> = {}
  try {
    const parsed = JSON.parse(localStorage.getItem(wallSitePositionStorageKey()) ?? '{}') as Record<string, unknown>
    if (parsed && typeof parsed === 'object') {
      Object.entries(parsed).forEach(([id, rawPosition]) => {
        if (!rawPosition || typeof rawPosition !== 'object') return
        const position = rawPosition as Record<string, unknown>
        const shelfIndex = Number(position.shelfIndex)
        const xRatio = Number(position.xRatio)
        const yRatio = Number(position.yRatio)
        if (Number.isFinite(shelfIndex) && Number.isFinite(xRatio) && Number.isFinite(yRatio)) {
          positions[id] = {
            shelfIndex: Math.max(0, Math.floor(shelfIndex)),
            xRatio: Math.min(1, Math.max(0, xRatio)),
            yRatio: Math.min(1, Math.max(0, yRatio)),
          }
          return
        }
        const x = Number(position.x)
        const y = Number(position.y)
        if (Number.isFinite(x) && Number.isFinite(y)) legacyPositions[id] = { x, y }
      })
    }
  } catch {
    // Ignore invalid historical layout data and fall back to the default wall arrangement.
  }
  wallSitePositions.value = positions
  legacyWallSitePositions.value = legacyPositions
  selectedWallSiteIds.value = []
  void nextTick(migrateLegacyWallSitePositions)
}

function saveWallSitePositions() {
  localStorage.setItem(wallSitePositionStorageKey(), JSON.stringify(wallSitePositions.value))
}

function wallSiteStyle(site: CommonSite) {
  const logoSize = Math.min(96, Math.max(24, Number(site.logo_size) || 46))
  const position = wallSitePositions.value[site.id]
  const style: Record<string, string> = {
    '--wall-site-logo-size': `${logoSize}px`,
  }
  if (!position) return style
  return {
    ...style,
    position: 'absolute',
    left: `${position.xRatio * 100}%`,
    top: `${position.yRatio * 100}%`,
    transform: 'translate(-50%, -50%)',
  }
}

function wallSitesForShelf(shelfIndex: number) {
  return commonSites.value.filter((site) => (wallSitePositions.value[site.id]?.shelfIndex ?? 0) === shelfIndex)
}

function selectedWallSitesForShelf(shelfIndex: number) {
  const selectedIds = new Set(selectedWallSiteIds.value)
  return wallSitesForShelf(shelfIndex).filter((site) => selectedIds.has(site.id))
}

function openWallSiteEditor(event: MouseEvent, site: CommonSite) {
  event.preventDefault()
  event.stopPropagation()
  if (!selectedBookshelfIsOwned.value) return
  selectedWallSiteIds.value = []
  wallSiteEditorId.value = site.id
  wallSiteInitial.value = {
    title: site.title, url: site.url, description: site.description,
    logo_size: Math.min(96, Math.max(24, Number(site.logo_size) || 46)),
  }
  wallSiteEditorPlacement.value = null
  wallSiteEditorVisible.value = true
}

function openNewWallSiteEditor() {
  const menu = shelfContextMenu.value
  if (!menu || !selectedBookshelfIsOwned.value) return
  wallSiteEditorId.value = null
  wallSiteInitial.value = { title: '', url: '', description: '', logo_size: 46 }
  wallSiteEditorPlacement.value = { shelfIndex: menu.shelfIndex, xRatio: menu.xRatio, yRatio: menu.yRatio }
  closeContextMenus()
  wallSiteEditorVisible.value = true
}

function saveWallSiteEditor(values: Omit<CommonSite, 'id'>, logo?: Blob) {
  if (!selectedBookshelfIsOwned.value) return
  const existing = commonSites.value.find(item => item.id === wallSiteEditorId.value)
  const previousUrl = existing?.url
  const id = existing?.id ?? (typeof crypto.randomUUID === 'function'
    ? `site-${crypto.randomUUID()}`
    : `site-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`)
  const site = { id, ...values }
  if (existing) commonSites.value = commonSites.value.map(item => item.id === id ? site : item)
  else {
    commonSites.value = [...commonSites.value, site]
    wallSitePositions.value = {
      ...wallSitePositions.value,
      [site.id]: wallSiteEditorPlacement.value ?? { shelfIndex: 0, xRatio: .5, yRatio: .25 },
    }
    saveWallSitePositions()
  }
  saveCommonSites(commonSites.value)
  wallSiteEditorVisible.value = false
  if (logo) setCommonSiteIconBlob(site.id, logo)
  else {
    try {
      if (!previousUrl || new URL(previousUrl).origin !== new URL(site.url).origin) removeCommonSiteIcon(site.id)
    } catch { removeCommonSiteIcon(site.id) }
    void loadCommonSiteIcon(site).catch(error => { console.warn('Failed to load website logo:', error) })
  }
}

function clampWallSiteRatio(pointerCoordinate: number, layerSize: number, itemSize: number) {
  if (layerSize <= 0) return 0.5
  const halfRatio = Math.min(0.5, itemSize / (2 * layerSize))
  return Math.min(1 - halfRatio, Math.max(halfRatio, pointerCoordinate / layerSize))
}

function materializeWallSitePositions() {
  const positions: Record<string, WallSitePosition> = { ...wallSitePositions.value }
  document.querySelectorAll<HTMLElement>('[data-wall-site-id]').forEach((element) => {
    const id = element.dataset.wallSiteId
    if (!id || positions[id]) return
    const layer = element.closest<HTMLElement>('.bookshelf-wall-sites')
    if (!layer) return
    const shelfIndex = Number(layer.dataset.wallShelfIndex)
    const layerRect = layer.getBoundingClientRect()
    const rect = element.getBoundingClientRect()
    positions[id] = {
      shelfIndex: Number.isFinite(shelfIndex) ? Math.max(0, Math.floor(shelfIndex)) : 0,
      xRatio: clampWallSiteRatio(rect.left + rect.width / 2 - layerRect.left, layerRect.width, rect.width),
      yRatio: clampWallSiteRatio(rect.top + rect.height / 2 - layerRect.top, layerRect.height, rect.height),
    }
  })
  wallSitePositions.value = positions
}

function migrateLegacyWallSitePositions() {
  if (!Object.keys(legacyWallSitePositions.value).length) return
  const layer = document.querySelector<HTMLElement>('[data-wall-shelf-index="0"]')
  if (!layer) return
  const layerRect = layer.getBoundingClientRect()
  const positions = { ...wallSitePositions.value }
  Object.entries(legacyWallSitePositions.value).forEach(([id, legacyPosition]) => {
    const element = document.querySelector<HTMLElement>(`[data-wall-site-id="${CSS.escape(id)}"]`)
    if (!element) return
    positions[id] = {
      shelfIndex: 0,
      xRatio: clampWallSiteRatio(legacyPosition.x + element.offsetWidth / 2, layerRect.width, element.offsetWidth),
      yRatio: clampWallSiteRatio(legacyPosition.y + element.offsetHeight / 2, layerRect.height, element.offsetHeight),
    }
    delete legacyWallSitePositions.value[id]
  })
  wallSitePositions.value = positions
  if (!Object.keys(legacyWallSitePositions.value).length) saveWallSitePositions()
}

function activateWallSiteDrag(siteId: string) {
  const element = document.querySelector<HTMLElement>(`[data-wall-site-id="${CSS.escape(siteId)}"]`)
  if (!element) return
  materializeWallSitePositions()
  selectedWallSiteIds.value = []
  draggingWallSiteId.value = siteId
}

function wallSiteMarqueeStyle(shelfIndex: number) {
  const marquee = wallSiteMarquee.value
  if (!marquee?.active || marquee.shelfIndex !== shelfIndex) return undefined
  const left = Math.min(marquee.startX, marquee.currentX)
  const top = Math.min(marquee.startY, marquee.currentY)
  return {
    left: `${left}px`,
    top: `${top}px`,
    width: `${Math.abs(marquee.currentX - marquee.startX)}px`,
    height: `${Math.abs(marquee.currentY - marquee.startY)}px`,
  }
}

function handleWallSelectionPointerDown(event: PointerEvent, shelfIndex: number, row: HTMLElement) {
  if (event.button !== 0 || !selectedBookshelfIsOwned.value || !commonSites.value.length) return
  const target = event.target as Element | null
  if (target?.closest('.book-group, .bookshelf-wall-site, .wall-site-selection-toolbar')) return
  const layer = row.querySelector<HTMLElement>('.bookshelf-wall-sites')
  if (!layer) return
  materializeWallSitePositions()
  const layerRect = layer.getBoundingClientRect()
  const x = Math.min(layerRect.width, Math.max(0, event.clientX - layerRect.left))
  const y = Math.min(layerRect.height, Math.max(0, event.clientY - layerRect.top))
  wallSiteMarquee.value = { shelfIndex, startX: x, startY: y, currentX: x, currentY: y, active: false }
  selectedWallSiteIds.value = []
  event.preventDefault()
  window.addEventListener('pointermove', handleWallSelectionPointerMove, { passive: false })
  window.addEventListener('pointerup', finishWallSelection, { once: true })
  window.addEventListener('pointercancel', finishWallSelection, { once: true })
}

function handleWallSelectionPointerMove(event: PointerEvent) {
  const marquee = wallSiteMarquee.value
  if (!marquee) return
  const layer = document.querySelector<HTMLElement>(`[data-wall-shelf-index="${marquee.shelfIndex}"]`)
  if (!layer) return
  const layerRect = layer.getBoundingClientRect()
  const currentX = Math.min(layerRect.width, Math.max(0, event.clientX - layerRect.left))
  const currentY = Math.min(layerRect.height, Math.max(0, event.clientY - layerRect.top))
  const active = marquee.active || Math.hypot(currentX - marquee.startX, currentY - marquee.startY) > 4
  wallSiteMarquee.value = { ...marquee, currentX, currentY, active }
  if (!active) return
  event.preventDefault()
  const selectionRect = {
    left: layerRect.left + Math.min(marquee.startX, currentX),
    right: layerRect.left + Math.max(marquee.startX, currentX),
    top: layerRect.top + Math.min(marquee.startY, currentY),
    bottom: layerRect.top + Math.max(marquee.startY, currentY),
  }
  selectedWallSiteIds.value = Array.from(layer.querySelectorAll<HTMLElement>('[data-wall-site-id]'))
    .filter((element) => {
      const rect = element.getBoundingClientRect()
      return rect.right >= selectionRect.left
        && rect.left <= selectionRect.right
        && rect.bottom >= selectionRect.top
        && rect.top <= selectionRect.bottom
    })
    .map((element) => element.dataset.wallSiteId)
    .filter((id): id is string => Boolean(id))
}

function finishWallSelection() {
  wallSiteMarquee.value = null
  window.removeEventListener('pointermove', handleWallSelectionPointerMove)
  window.removeEventListener('pointerup', finishWallSelection)
  window.removeEventListener('pointercancel', finishWallSelection)
}

function wallSiteSelectionToolbarStyle(shelfIndex: number) {
  const sites = selectedWallSitesForShelf(shelfIndex)
  if (sites.length < 2) return undefined
  const positions = sites.map((site) => wallSitePositions.value[site.id]).filter(Boolean)
  const xRatio = positions.reduce((total, position) => total + position.xRatio, 0) / positions.length
  const lowestRatio = Math.max(...positions.map((position) => position.yRatio))
  return {
    left: `${xRatio * 100}%`,
    top: `${Math.min(88, lowestRatio * 100 + 24)}%`,
  }
}

function standardizeSelectedWallSites(shelfIndex: number) {
  materializeWallSitePositions()
  const sites = selectedWallSitesForShelf(shelfIndex)
  const layer = document.querySelector<HTMLElement>(`[data-wall-shelf-index="${shelfIndex}"]`)
  if (!layer || sites.length < 2) return
  const layerRect = layer.getBoundingClientRect()
  const items = sites.map((site) => {
    const element = layer.querySelector<HTMLElement>(`[data-wall-site-id="${CSS.escape(site.id)}"]`)
    const position = wallSitePositions.value[site.id]
    if (!element || !position) return null
    return {
      id: site.id,
      width: element.offsetWidth,
      height: element.offsetHeight,
      x: position.xRatio * layerRect.width,
      y: position.yRatio * layerRect.height,
    }
  }).filter((item): item is NonNullable<typeof item> => Boolean(item))
  if (items.length < 2) return
  const xRange = Math.max(...items.map((item) => item.x)) - Math.min(...items.map((item) => item.x))
  const yRange = Math.max(...items.map((item) => item.y)) - Math.min(...items.map((item) => item.y))
  const nextPositions = { ...wallSitePositions.value }
  if (xRange >= yRange) {
    items.sort((left, right) => left.x - right.x)
    const gap = 12
    const totalWidth = items.reduce((total, item) => total + item.width, 0) + gap * (items.length - 1)
    const currentCenter = items.reduce((total, item) => total + item.x, 0) / items.length
    let cursor = Math.min(Math.max(0, currentCenter - totalWidth / 2), Math.max(0, layerRect.width - totalWidth))
    const targetY = items.reduce((total, item) => total + item.y, 0) / items.length
    items.forEach((item) => {
      const x = cursor + item.width / 2
      nextPositions[item.id] = {
        shelfIndex,
        xRatio: clampWallSiteRatio(x, layerRect.width, item.width),
        yRatio: clampWallSiteRatio(targetY, layerRect.height, item.height),
      }
      cursor += item.width + gap
    })
  } else {
    items.sort((left, right) => left.y - right.y)
    const gap = 12
    const totalHeight = items.reduce((total, item) => total + item.height, 0) + gap * (items.length - 1)
    const currentCenter = items.reduce((total, item) => total + item.y, 0) / items.length
    let cursor = Math.min(Math.max(0, currentCenter - totalHeight / 2), Math.max(0, layerRect.height - totalHeight))
    const targetX = items.reduce((total, item) => total + item.x, 0) / items.length
    items.forEach((item) => {
      const y = cursor + item.height / 2
      nextPositions[item.id] = {
        shelfIndex,
        xRatio: clampWallSiteRatio(targetX, layerRect.width, item.width),
        yRatio: clampWallSiteRatio(y, layerRect.height, item.height),
      }
      cursor += item.height + gap
    })
  }
  wallSitePositions.value = nextPositions
  saveWallSitePositions()
}

function handleWallSitePointerDown(event: PointerEvent, siteId: string) {
  if (event.button !== 0) return
  pendingWallSiteId = siteId
  wallSitePointerStartX = event.clientX
  wallSitePointerStartY = event.clientY
  if (wallSitePressTimer) clearTimeout(wallSitePressTimer)
  wallSitePressTimer = setTimeout(() => activateWallSiteDrag(siteId), 350)
  window.addEventListener('pointermove', handleWallSitePointerMove, { passive: false })
  window.addEventListener('pointerup', handleWallSitePointerUp, { once: true })
  window.addEventListener('pointercancel', handleWallSitePointerCancel, { once: true })
}

function handleWallSitePointerMove(event: PointerEvent) {
  if (!pendingWallSiteId) return
  const deltaX = event.clientX - wallSitePointerStartX
  const deltaY = event.clientY - wallSitePointerStartY
  if (!draggingWallSiteId.value) {
    if (Math.hypot(deltaX, deltaY) <= 8) return
    if (wallSitePressTimer) clearTimeout(wallSitePressTimer)
    wallSitePressTimer = null
    activateWallSiteDrag(pendingWallSiteId)
    if (!draggingWallSiteId.value) return
  }
  event.preventDefault()
  growBookshelfNearPointer(event)
  const element = document.querySelector<HTMLElement>(
    `[data-wall-site-id="${CSS.escape(draggingWallSiteId.value)}"]`,
  )
  if (!element) return
  const targetRow = document.elementsFromPoint(event.clientX, event.clientY)
    .map((target) => target.closest<HTMLElement>('.bookshelf-row'))
    .find((row): row is HTMLElement => Boolean(row))
  const layer = targetRow?.querySelector<HTMLElement>('.bookshelf-wall-sites')
  if (!targetRow || !layer) return
  const shelfIndex = Number(targetRow.dataset.shelfIndex)
  if (!Number.isFinite(shelfIndex)) return
  const layerRect = layer.getBoundingClientRect()
  wallSitePositions.value = {
    ...wallSitePositions.value,
    [draggingWallSiteId.value]: {
      shelfIndex: Math.max(0, Math.floor(shelfIndex)),
      xRatio: clampWallSiteRatio(event.clientX - layerRect.left, layerRect.width, element.offsetWidth),
      yRatio: clampWallSiteRatio(event.clientY - layerRect.top, layerRect.height, element.offsetHeight),
    },
  }
}

function finishWallSitePointerInteraction() {
  if (wallSitePressTimer) clearTimeout(wallSitePressTimer)
  wallSitePressTimer = null
  pendingWallSiteId = null
  draggingWallSiteId.value = null
  window.removeEventListener('pointermove', handleWallSitePointerMove)
  window.removeEventListener('pointerup', handleWallSitePointerUp)
  window.removeEventListener('pointercancel', handleWallSitePointerCancel)
}

function handleWallSitePointerUp() {
  const draggedSiteId = draggingWallSiteId.value
  if (draggedSiteId) {
    suppressWallSiteClickId = draggedSiteId
    saveWallSitePositions()
    setTimeout(() => {
      if (suppressWallSiteClickId === draggedSiteId) suppressWallSiteClickId = null
    }, 0)
  }
  finishWallSitePointerInteraction()
}

function handleWallSitePointerCancel() {
  finishWallSitePointerInteraction()
}

function handleWallSiteClick(event: MouseEvent, siteId: string) {
  if (suppressWallSiteClickId !== siteId) return
  event.preventDefault()
  event.stopPropagation()
}

function handleCommonSitesStorage(event: StorageEvent) {
  if (event.key === 'codeyun.notes.commonSites.v1') {
    loadBookshelfWallSites()
  }
}

function commonSiteIconUrl(site: CommonSite) {
  return commonSiteIconUrls.value[site.id] ?? ''
}

function handleCommonSiteIconError(site: CommonSite) {
  removeCommonSiteIcon(site.id)
}

function commonSiteFallbackLabel(site: CommonSite) {
  return site.title.trim().slice(0, 2).toUpperCase() || '站'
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
  const catalog = skillBookCatalog.value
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
    ...(skillBookReadingState.value?.updated_at
      ? [tooltipField('页码', `${skillBookReadingState.value.current_page}/${catalog.estimated_page_count}`)]
      : []),
    tooltipField('内容', '按需读取本地最新文件'),
  ].join('\n')
}

function openSkillBookReader() {
  if (suppressNextBookClick) {
    return
  }
  void readerWorkspace.open({ kind: 'skill', id: 'local-skill', title: skillBookCatalog.value?.title, bookshelfId: selectedBookshelfId.value }).catch(() => undefined)
}

function openLinuxDoBookReader(bookId: string) {
  selectedLinuxDoBookId.value = bookId
  const book = linuxDoBooks.value.find(book => book.id === bookId)
  void readerWorkspace.open({ kind: 'ebook', id: bookId, title: book ? readerFileTitle(book.title, book.original_filename, book.format) : undefined, bookshelfId: selectedBookshelfId.value, pageSize: selectedBookshelf.value?.logical_page_target_characters ?? 1600, readingMode: selectedReaderMode.value }).catch(() => undefined)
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

function handleLinuxDoBookClick(event: MouseEvent, bookId: string) {
  if (suppressNextBookClick) {
    event.preventDefault()
    return
  }
  openLinuxDoBookReader(bookId)
}

function openLinuxDoBookContextMenu(event: MouseEvent, bookId: string) {
  event.preventDefault()
  event.stopPropagation()
  closeContextMenus()
  const menuWidth = 128
  const menuHeight = 124
  linuxDoBookContextMenu.value = {
    bookId,
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
  }
}

async function deleteContextLinuxDoBook() {
  const book = linuxDoBooks.value.find((item) => item.id === linuxDoBookContextMenu.value?.bookId)
  linuxDoBookContextMenu.value = null
  if (!book) return
  try {
    await ElMessageBox.confirm(
      `确定删除《${book.title}》？阅读进度及已导入的图书内容也会删除。`,
      '删除图书',
      {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
    await deleteLinuxDoBook(book.id)
    await Promise.all([reloadLinuxDoBooks(), reloadFolders()])
    ElMessage.success('图书已删除')
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    console.warn('Failed to delete dynamic book:', error)
    ElMessage.error('删除图书失败')
  }
}

function openLinuxDoBookMetadataEditor() {
  const book = linuxDoBooks.value.find((item) => item.id === linuxDoBookContextMenu.value?.bookId)
  linuxDoBookContextMenu.value = null
  if (!book) return
  linuxDoBookMetadataId.value = book.id
  dialogErrors.value['ebook-metadata'] = ''
  linuxDoBookMetadataVisible.value = true
}

async function saveLinuxDoBookMetadata(values: BookMetadataValues) {
  const title = values.title.trim()
  if (!title || linuxDoBookMetadataSaving.value || !linuxDoBooks.value.some(book => book.id === linuxDoBookMetadataId.value)) return
  dialogErrors.value['ebook-metadata'] = ''
  linuxDoBookMetadataSaving.value = true
  try {
    const updated = await updateLinuxDoBookMetadata(linuxDoBookMetadataId.value, {
      title,
      author: values.author.trim(),
      start_date: values.startDate.trim(),
      cover_color: values.color || '#294f6d',
    })
    linuxDoBooks.value = linuxDoBooks.value.map((book) => book.id === updated.id ? updated : book)
    linuxDoBookMetadataVisible.value = false
    ElMessage.success('动态书本元数据已保存')
  } catch (error) {
    console.warn('Failed to update dynamic book metadata:', error)
    dialogErrors.value['ebook-metadata'] = '保存动态书本元数据失败'
  } finally {
    linuxDoBookMetadataSaving.value = false
  }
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
    dragX: draggingLinuxDoBookId.value === book.id ? bookDragOffsetX.value : 0,
    dragY: draggingLinuxDoBookId.value === book.id ? bookDragOffsetY.value : 0,
    readingProgress,
  })
}

function handleLinuxDoBookReadingStateUpdated(state: LinuxDoBookReadingState) {
  const book = linuxDoBooks.value.find(item => item.id === state.book_id)
  if (book) book.reading_state = state
}

async function reloadLinuxDoBooks() {
  if (!selectedBookshelfId.value) {
    linuxDoBooks.value = []
    return
  }
  try {
    const books = await fetchLinuxDoBooks(selectedBookshelfId.value)
    linuxDoBooks.value = books
    syncRuanyfWeeklyCommonSiteUrl(books)
  } catch (error) {
    console.warn('Failed to load imported LINUX DO books:', error)
    linuxDoBooks.value = []
  }
}

function openSkillBookContextMenu(event: MouseEvent) {
  event.preventDefault()
  event.stopPropagation()
  if (!skillBookCatalog.value) {
    return
  }
  closeContextMenus()
  const menuWidth = 128
  const menuHeight = 124
  skillBookContextMenu.value = {
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
  }
}

async function deleteContextSkillBook() {
  const catalog = skillBookCatalog.value
  skillBookContextMenu.value = null
  if (!catalog?.is_owned) return
  try {
    await ElMessageBox.confirm(
      `确定从图书馆删除《${catalog.title}》？本地 Skill 文件不会被删除。`,
      '删除图书',
      {
        confirmButtonText: '删除',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
    await deleteLocalSkillBook()
    skillBookCatalog.value = null
    skillBookReadingState.value = null
    await reloadFolders()
    ElMessage.success('图书已删除')
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    console.warn('Failed to delete local Skill book:', error)
    ElMessage.error('删除图书失败')
  }
}

function handleSkillBookPointerDown(event: PointerEvent) {
  if (event.button !== 0 || !skillBookCatalog.value?.is_owned) {
    return
  }
  pointerDragSkillBook = true
  pointerStartX = event.clientX
  pointerStartY = event.clientY
  pointerMoved = false
  window.addEventListener('pointermove', handleSkillBookPointerMove, { passive: false })
  window.addEventListener('pointerup', handleSkillBookPointerUp)
  window.addEventListener('pointercancel', handleSkillBookPointerCancel, { once: true })
}

function handleSkillBookPointerMove(event: PointerEvent) {
  if (!pointerDragSkillBook) {
    return
  }
  if (!pointerMoved && Math.hypot(event.clientX - pointerStartX, event.clientY - pointerStartY) < 6) {
    return
  }
  pointerMoved = true
  draggingSkillBook.value = true
  bookDragOffsetX.value = event.clientX - pointerStartX
  bookDragOffsetY.value = event.clientY - pointerStartY
  event.preventDefault()
  growBookshelfNearPointer(event)
  const skillBookGroupKey = `skill-book-${skillBookCatalog.value?.id ?? 'local'}`
  const dropTarget = resolveDynamicBookDropTarget(event, skillBookGroupKey)
  dragOverShelfIndex.value = dropTarget?.shelfIndex ?? null
  dragOverPlacementKey.value = dropTarget?.beforePlacementKey ?? null
  const targetPdfId = Number(document.elementFromPoint(event.clientX, event.clientY)
    ?.closest<HTMLElement>('[data-pdf-id]')?.dataset.pdfId)
  dragOverPdfId.value = Number.isInteger(targetPdfId) ? targetPdfId : null
}

async function handleSkillBookPointerUp(event: PointerEvent) {
  window.removeEventListener('pointermove', handleSkillBookPointerMove)
  window.removeEventListener('pointerup', handleSkillBookPointerUp)
  window.removeEventListener('pointercancel', handleSkillBookPointerCancel)
  const catalog = skillBookCatalog.value
  const skillBookGroupKey = `skill-book-${catalog?.id ?? 'local'}`
  const dropTarget = pointerDragSkillBook
    ? resolveDynamicBookDropTarget(event, skillBookGroupKey)
    : null
  if (pointerMoved && catalog && dropTarget) {
    event.preventDefault()
    suppressNextBookClick = true
    if (dropTarget.folderId) {
      try {
        const placement = await updateLocalSkillBookPlacement({
          bookshelf_id: selectedBookshelfId.value,
          shelf_index: dropTarget.shelfIndex,
          position_index: dropTarget.positionIndex,
          orientation: catalog.bookshelf_placement.orientation,
          folder_id: dropTarget.folderId,
        })
        catalog.bookshelf_placement = placement
        skillBookCatalog.value = { ...catalog }
        await reloadFolders()
      } catch (error) {
        console.warn('Failed to move local Skill book:', error)
        ElMessage.error('保存动态书本位置失败')
      }
    } else {
      movePlacementToShelf(skillBookGroupKey, dropTarget.shelfIndex, dropTarget.beforePlacementKey)
    }
  }
  handleSkillBookPointerCancel()
  setTimeout(() => {
    suppressNextBookClick = false
  }, 0)
}

function handleSkillBookPointerCancel() {
  window.removeEventListener('pointermove', handleSkillBookPointerMove)
  window.removeEventListener('pointerup', handleSkillBookPointerUp)
  pointerDragSkillBook = false
  pointerMoved = false
  draggingSkillBook.value = false
  dragOverShelfIndex.value = null
  dragOverPdfId.value = null
  dragOverPlacementKey.value = null
  bookDragOffsetX.value = 0
  bookDragOffsetY.value = 0
}

function resolveDynamicBookDropTarget(event: PointerEvent, ignoredGroupKey: string) {
  const target = document.elementFromPoint(event.clientX, event.clientY)
  const targetShelf = target?.closest<HTMLElement>('.bookshelf-row')
  const shelfIndex = Number(targetShelf?.dataset.shelfIndex)
  if (!targetShelf || !Number.isInteger(shelfIndex) || shelfIndex < 0) {
    return null
  }
  const groups = Array.from(targetShelf.querySelectorAll<HTMLElement>('.book-group'))
    .filter((group) => group.dataset.groupKey !== ignoredGroupKey)
  const nextGroup = groups.find((group) => (
    event.clientX < group.getBoundingClientRect().left + group.getBoundingClientRect().width / 2
  ))
  const positions = groups
    .map((group) => Number(group.dataset.positionIndex))
    .filter((position) => Number.isInteger(position) && position >= 0)
  const nextPosition = Number(nextGroup?.dataset.positionIndex)
  return {
    shelfIndex,
    beforePlacementKey: nextGroup?.dataset.groupKey ?? null,
    positionIndex: Number.isInteger(nextPosition)
      ? nextPosition
      : Math.max(-1, ...positions) + 1,
    folderId: target?.closest<HTMLElement>('.library-folder')?.dataset.folderId ?? null,
  }
}

function handleLinuxDoBookPointerDown(event: PointerEvent, bookId: string) {
  if (event.button !== 0 || !selectedBookshelfIsOwned.value) {
    return
  }
  pointerDragLinuxDoBookId = bookId
  pointerStartX = event.clientX
  pointerStartY = event.clientY
  pointerMoved = false
  window.addEventListener('pointermove', handleLinuxDoBookPointerMove, { passive: false })
  window.addEventListener('pointerup', handleLinuxDoBookPointerUp)
  window.addEventListener('pointercancel', handleLinuxDoBookPointerCancel, { once: true })
}

function handleLinuxDoBookPointerMove(event: PointerEvent) {
  if (!pointerDragLinuxDoBookId) {
    return
  }
  if (!pointerMoved && Math.hypot(event.clientX - pointerStartX, event.clientY - pointerStartY) < 6) {
    return
  }
  pointerMoved = true
  draggingLinuxDoBookId.value = pointerDragLinuxDoBookId
  bookDragOffsetX.value = event.clientX - pointerStartX
  bookDragOffsetY.value = event.clientY - pointerStartY
  event.preventDefault()
  growBookshelfNearPointer(event)
  const dropTarget = resolveDynamicBookDropTarget(event, `linux-do-book-${pointerDragLinuxDoBookId}`)
  dragOverShelfIndex.value = dropTarget?.shelfIndex ?? null
  dragOverPlacementKey.value = dropTarget?.beforePlacementKey ?? null
}

async function handleLinuxDoBookPointerUp(event: PointerEvent) {
  window.removeEventListener('pointermove', handleLinuxDoBookPointerMove)
  window.removeEventListener('pointerup', handleLinuxDoBookPointerUp)
  window.removeEventListener('pointercancel', handleLinuxDoBookPointerCancel)
  const bookId = pointerDragLinuxDoBookId
  const book = linuxDoBooks.value.find((item) => item.id === bookId)
  const dropTarget = pointerDragLinuxDoBookId
    ? resolveDynamicBookDropTarget(event, `linux-do-book-${pointerDragLinuxDoBookId}`)
    : null
  if (pointerMoved && book && dropTarget) {
    event.preventDefault()
    suppressNextBookClick = true
    if (dropTarget.folderId) {
      try {
        book.bookshelf_placement = await updateLinuxDoBookPlacement(book.id, {
          bookshelf_id: selectedBookshelfId.value,
          shelf_index: dropTarget.shelfIndex,
          position_index: dropTarget.positionIndex,
          orientation: book.bookshelf_placement.orientation,
          folder_id: dropTarget.folderId,
        })
        linuxDoBooks.value = [...linuxDoBooks.value]
        await reloadFolders()
      } catch (error) {
        console.warn('Failed to move LINUX DO book:', error)
        ElMessage.error('保存动态书本位置失败')
      }
    } else {
      movePlacementToShelf(
        `linux-do-book-${book.id}`,
        dropTarget.shelfIndex,
        dropTarget.beforePlacementKey,
      )
    }
  }
  handleLinuxDoBookPointerCancel()
  setTimeout(() => {
    suppressNextBookClick = false
  }, 0)
}

function handleLinuxDoBookPointerCancel() {
  window.removeEventListener('pointermove', handleLinuxDoBookPointerMove)
  window.removeEventListener('pointerup', handleLinuxDoBookPointerUp)
  pointerDragLinuxDoBookId = null
  pointerMoved = false
  draggingLinuxDoBookId.value = null
  dragOverShelfIndex.value = null
  dragOverPlacementKey.value = null
  bookDragOffsetX.value = 0
  bookDragOffsetY.value = 0
}

function openSkillBookMetadataEditor() {
  skillBookContextMenu.value = null
  if (!skillBookCatalog.value?.is_owned) return
  dialogErrors.value['skill-metadata'] = ''
  skillBookMetadataVisible.value = true
}

async function saveSkillBookMetadata(format: string, date: string) {
  if (!skillBookCatalog.value?.is_owned || skillBookMetadataSaving.value) return
  dialogErrors.value['skill-metadata'] = ''
  skillBookMetadataSaving.value = true
  try {
    skillBookCatalog.value = await updateLocalSkillBookMetadata({
      page_format: format,
      start_date: date.trim(),
    })
    skillBookMetadataVisible.value = false
    void fetchLocalSkillBookReadingState().then(state => { skillBookReadingState.value = state })
      .catch(error => { console.warn('Failed to refresh Skill book reading state:', error) })
    ElMessage.success('动态书本元数据已保存')
  } catch (error) {
    console.warn('Failed to update Skill book metadata:', error)
    dialogErrors.value['skill-metadata'] = '保存动态书本元数据失败'
  } finally {
    skillBookMetadataSaving.value = false
  }
}

function handleSkillBookCatalogUpdated(catalog: SkillBookCatalog) {
  skillBookCatalog.value = catalog
}

function handleSkillBookReadingStateUpdated(state: SkillBookReadingState) {
  skillBookReadingState.value = state
}

async function reloadSkillBookCatalog() {
  if (!selectedBookshelfId.value) {
    skillBookCatalog.value = null
    skillBookReadingState.value = null
    return
  }
  try {
    skillBookCatalog.value = await fetchLocalSkillBookCatalog(selectedBookshelfId.value)
  } catch (error) {
    if ((error as { response?: { status?: number } }).response?.status !== 404) {
      console.warn('Failed to load local Skill book:', error)
    }
    skillBookCatalog.value = null
    skillBookReadingState.value = null
    return
  }
  try {
    skillBookReadingState.value = await fetchLocalSkillBookReadingState()
  } catch (error) {
    console.warn('Failed to load local Skill reading state:', error)
    skillBookReadingState.value = null
  }
}

async function fetchSkillBookBundle(bookshelfId: string) {
  const [catalogResult, stateResult] = await Promise.allSettled([
    fetchLocalSkillBookCatalog(bookshelfId),
    fetchLocalSkillBookReadingState(),
  ])
  if (catalogResult.status === 'rejected') {
    if ((catalogResult.reason as { response?: { status?: number } }).response?.status !== 404) {
      throw catalogResult.reason
    }
    return { catalog: null, readingState: null }
  }
  if (stateResult.status === 'rejected') {
    console.warn('Failed to load local Skill reading state:', stateResult.reason)
  }
  return {
    catalog: catalogResult.value,
    readingState: stateResult.status === 'fulfilled' ? stateResult.value : null,
  }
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
  return router.resolve(readerLocation({ kind: 'pdf', id: String(pdfId) })).href
}

function setViewMode(mode: PdfViewMode) {
  viewMode.value = mode
  localStorage.setItem(PDF_LIBRARY_VIEW_MODE_KEY, mode)
}

function restoreViewMode() {
  const savedMode = localStorage.getItem(PDF_LIBRARY_VIEW_MODE_KEY)
  if (savedMode === 'bookshelf' || savedMode === 'list' || savedMode === 'structured') {
    viewMode.value = savedMode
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
  dragX: number
  dragY: number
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
    '--book-drag-x': `${options.dragX}px`,
    '--book-drag-y': `${options.dragY}px`,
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
  const coverImageUrl = bookCoverImageUrls.value.get(document.id)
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
    '--book-drag-x': document.id === draggingPdfId.value ? `${bookDragOffsetX.value}px` : '0px',
    '--book-drag-y': document.id === draggingPdfId.value ? `${bookDragOffsetY.value}px` : '0px',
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

async function ensureBookCoverImage(document: PdfDocumentSummary) {
  if (bookCoverImageUrls.value.has(document.id) || loadingBookCoverIds.has(document.id)) {
    return
  }
  loadingBookCoverIds.add(document.id)
  try {
    const blob = await fetchPdfPagePreview(document.id, 1)
    const nextUrls = new Map(bookCoverImageUrls.value)
    nextUrls.set(document.id, URL.createObjectURL(blob))
    bookCoverImageUrls.value = nextUrls
  } catch (error) {
    console.warn('Failed to load PDF cover image:', error)
  } finally {
    loadingBookCoverIds.delete(document.id)
  }
}

function ensureFacingCoverImages(sourceDocuments: PdfDocumentSummary[]) {
  for (const document of sourceDocuments) {
    if (bookOrientation(document) === 'cover_front') {
      void ensureBookCoverImage(document)
    }
  }
}

function releaseBookCoverImages() {
  for (const imageUrl of bookCoverImageUrls.value.values()) {
    URL.revokeObjectURL(imageUrl)
  }
  bookCoverImageUrls.value = new Map()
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
  const occupiedShelfIndices = [
    ...documents.value.map((document) => document.bookshelf_placement?.shelf_index ?? 0),
    ...libraryFolders.value.map((folder) => folder.shelf_index),
    ...Object.values(wallSitePositions.value).map((position) => position.shelfIndex),
    ...linuxDoBooks.value.map((book) => book.bookshelf_placement.shelf_index),
    ...(showLocalSkillBook.value && skillBookCatalog.value
      ? [skillBookCatalog.value.bookshelf_placement.shelf_index]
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
  const originalOrder = new Map(documents.value.map((document, index) => [document.id, index]))
  const rowCount = Math.max(
    bookshelfCanvasMinRowCount.value,
    contentDrivenBookshelfRowCount(),
  )
  const rows = Array.from({ length: rowCount }, () => [] as PdfDocumentSummary[])
  const orderedDocuments = [...documents.value].sort((left, right) => {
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

function clearBookDragState() {
  draggingPdfId.value = null
  dragOverPdfId.value = null
  dragOverShelfIndex.value = null
  dragOverPlacementKey.value = null
  bookDragOffsetX.value = 0
  bookDragOffsetY.value = 0
}

function closeBookContextMenu() {
  bookContextMenu.value = null
  skillBookContextMenu.value = null
  linuxDoBookContextMenu.value = null
}

function closeBookshelfContextMenu() {
  bookshelfContextMenu.value = null
}

function closeShelfContextMenu() {
  shelfContextMenu.value = null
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
  const document = documents.value.find((item) => item.id === pdfId)
  const canDelete = document ? canDeleteBook(document) : false
  const actionCount = (selectedBookshelfIsOwned.value ? 1 : 0)
    + 1 // Whole-book offline download is available to every reader.
    + (document && canEditBookMetadata(document) ? 1 : 0)
    + (!selectedBookshelfIsOwned.value ? 1 : 0)
    + (canDelete ? 1 : 0)
  const menuHeight = 8 + actionCount * 32 + (canDelete ? 9 : 0)
  bookContextMenu.value = {
    pdfId,
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
  }
}

function openBookshelfContextMenu(event: MouseEvent, bookshelfId: string) {
  event.preventDefault()
  event.stopPropagation()
  closeBookContextMenu()
  closeShelfContextMenu()
  const menuWidth = 128
  const bookshelf = bookshelves.value.find((item) => item.id === bookshelfId)
  const menuHeight = bookshelf?.is_owned
    ? (bookshelf.book_count === 0 && bookshelf.folder_count === 0 ? 116 : 76)
    : 42
  bookshelfContextMenu.value = {
    bookshelfId,
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
  }
}

function handleContextMenuKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    closeContextMenus()
    selectedWallSiteIds.value = []
    finishWallSelection()
  }
}

function nextBookOrientation(orientation: PdfBookshelfOrientation): PdfBookshelfOrientation {
  const currentIndex = BOOK_ORIENTATION_CYCLE.indexOf(orientation)
  return BOOK_ORIENTATION_CYCLE[(currentIndex + 1) % BOOK_ORIENTATION_CYCLE.length] ?? 'spine_vertical'
}

function rotateBook(pdfId: number) {
  if (!selectedBookshelfIsOwned.value) {
    return
  }
  const document = documents.value.find((item) => item.id === pdfId)
  if (!document) {
    return
  }
  const orientation = nextBookOrientation(bookOrientation(document))
  applyBookshelfRows(buildBookshelfRows(), new Map([[pdfId, orientation]]))
  if (orientation === 'cover_front') {
    void ensureBookCoverImage(document)
  }
}

function applyBookshelfRows(
  rows: PdfDocumentSummary[][],
  orientationOverrides: ReadonlyMap<number, PdfBookshelfOrientation> = new Map(),
  persist = true,
) {
  const placements: PdfBookshelfPlacement[] = []
  for (const [rowIndex, row] of rows.entries()) {
    for (const [positionIndex, document] of row.entries()) {
      const placement: PdfBookshelfPlacement = {
        pdf_id: document.id,
        shelf_index: rowIndex,
        position_index: positionIndex,
        orientation: orientationOverrides.get(document.id) ?? bookOrientation(document),
      }
      document.bookshelf_placement = placement
      placements.push(placement)
    }
  }
  documents.value = [...documents.value]
  if (persist) {
    queueBookshelfLayoutSave(placements)
  }
  return placements
}

function rotateContextBook() {
  const pdfId = bookContextMenu.value?.pdfId
  if (pdfId == null) {
    return
  }
  closeBookContextMenu()
  rotateBook(pdfId)
}

async function rotateContextSkillBook() {
  const catalog = skillBookCatalog.value
  closeBookContextMenu()
  if (!catalog || !catalog.is_owned) {
    return
  }
  try {
    catalog.bookshelf_placement = await updateLocalSkillBookPlacement({
      bookshelf_id: catalog.bookshelf_placement.bookshelf_id,
      shelf_index: catalog.bookshelf_placement.shelf_index,
      position_index: catalog.bookshelf_placement.position_index,
      orientation: nextBookOrientation(catalog.bookshelf_placement.orientation),
      folder_id: catalog.bookshelf_placement.folder_id ?? null,
    })
    skillBookCatalog.value = { ...catalog }
  } catch (error) {
    console.warn('Failed to rotate local Skill book:', error)
    ElMessage.error('保存图书旋转状态失败')
  }
}

async function rotateContextLinuxDoBook() {
  const bookId = linuxDoBookContextMenu.value?.bookId
  const book = linuxDoBooks.value.find((item) => item.id === bookId)
  closeBookContextMenu()
  if (!book || !selectedBookshelfIsOwned.value) {
    return
  }
  try {
    book.bookshelf_placement = await updateLinuxDoBookPlacement(book.id, {
      ...book.bookshelf_placement,
      orientation: nextBookOrientation(book.bookshelf_placement.orientation),
    })
    linuxDoBooks.value = [...linuxDoBooks.value]
  } catch (error) {
    console.warn('Failed to rotate dynamic book:', error)
    ElMessage.error('保存图书旋转状态失败')
  }
}

function openCopyBookDialog() {
  copyBookPdfId.value = bookContextMenu.value?.pdfId ?? null
  closeBookContextMenu()
  dialogErrors.value.copy = ''
  copyBookVisible.value = copyBookPdfId.value != null && ownedBookshelves.value.length > 0
}

async function saveCopyBook(targetBookshelfId: string, includeNotes: boolean) {
  if (copyBookPdfId.value == null || copyBookSaving.value || !ownedBookshelves.value.some(shelf => shelf.id === targetBookshelfId)) return
  dialogErrors.value.copy = ''
  copyBookSaving.value = true
  try {
    await copyPdfToOwnLibrary(copyBookPdfId.value, {
      target_bookshelf_id: targetBookshelfId,
      shelf_index: 0,
      include_notes: includeNotes,
      include_reading_progress: false,
    })
    copyBookVisible.value = false
    await reloadBookshelves()
    ElMessage.success('已复制到自己的书柜，笔记与原书互不影响')
  } catch (error) {
    console.warn('Failed to copy shared PDF:', error)
    dialogErrors.value.copy = '复制图书失败'
  } finally {
    copyBookSaving.value = false
  }
}

function canEditBookMetadata(document: PdfDocumentSummary) {
  return document.access.role === 'editor' || document.access.role === 'manager'
}

function canDeleteBook(document: PdfDocumentSummary) {
  return selectedBookshelfIsOwned.value && document.bookshelf_placement != null
}

const canDeleteBookOriginalFile = computed(() => {
  const document = deleteBookDialogDocument.value
  return Boolean(document && (
    document.owner_user_id === currentUserId.value
    || userStore.user?.is_superuser
  ))
})

function releaseBookCoverImage(pdfId: number) {
  const imageUrl = bookCoverImageUrls.value.get(pdfId)
  if (!imageUrl) return
  URL.revokeObjectURL(imageUrl)
  const nextUrls = new Map(bookCoverImageUrls.value)
  nextUrls.delete(pdfId)
  bookCoverImageUrls.value = nextUrls
}

function deleteContextBook() {
  const pdfId = bookContextMenu.value?.pdfId
  const document = documents.value.find((item) => item.id === pdfId)
  closeBookContextMenu()
  if (!document || !canDeleteBook(document)) return
  deleteBookDialogDocument.value = document
  deleteBookDialogBookshelfName.value = selectedBookshelf.value?.name || '当前书柜'
  dialogErrors.value.delete = ''
  deleteBookDialogVisible.value = true
}

async function deleteBookReference() {
  const document = deleteBookDialogDocument.value
  if (!document || deleteBookDialogSaving.value) return
  dialogErrors.value.delete = ''
  deleteBookDialogSaving.value = true
  try {
    await removePdfDocumentFromMyLibrary(document.id)
    releaseBookCoverImage(document.id)
    deleteBookDialogVisible.value = false
    await Promise.all([reloadBookshelves(), reloadDocuments({ silent: true }), reloadFolders()])
    ElMessage.success('图书引用已删除')
  } catch (error) {
    console.warn('Failed to remove PDF reference:', error)
    dialogErrors.value.delete = '删除图书引用失败'
  } finally {
    deleteBookDialogSaving.value = false
  }
}

async function deleteBookOriginalFile() {
  const document = deleteBookDialogDocument.value
  if (!document || !canDeleteBookOriginalFile.value || deleteBookDialogSaving.value) return
  dialogErrors.value.delete = ''
  deleteBookDialogSaving.value = true
  try {
    await deletePdfDocument(document.id)
    releaseBookCoverImage(document.id)
    deleteBookDialogVisible.value = false
    await Promise.all([reloadBookshelves(), reloadDocuments({ silent: true }), reloadFolders()])
    ElMessage.success('图书原文件已删除')
  } catch (error) {
    console.warn('Failed to delete PDF source resource:', error)
    dialogErrors.value.delete = '删除图书原文件失败'
  } finally {
    deleteBookDialogSaving.value = false
  }
}

function openMetadataEditorFromContext() {
  const pdfId = bookContextMenu.value?.pdfId
  const document = documents.value.find((item) => item.id === pdfId)
  closeBookContextMenu()
  if (!document || !canEditBookMetadata(document)) {
    return
  }
  metadataEditorPdfId.value = document.id
  dialogErrors.value['pdf-metadata'] = ''
  metadataEditorVisible.value = true
}

async function saveMetadataEditor(values: PdfMetadataValues) {
  const pdfId = metadataEditorPdfId.value
  const document = documents.value.find(book => book.id === pdfId)
  const displayTitle = values.title.trim()
  if (pdfId == null || !document || !canEditBookMetadata(document) || !displayTitle || metadataEditorSaving.value) return
  dialogErrors.value['pdf-metadata'] = ''
  metadataEditorSaving.value = true
  try {
    const updatedDocument = await updatePdfDocumentMetadata(pdfId, {
      display_title: displayTitle,
      display_author: values.author.trim(),
      start_date: values.startDate.trim(),
      display_subtitle: values.subtitle.trim(),
      display_translator: values.translator.trim(),
      display_edition: values.edition.trim(),
      display_volume: values.volume.trim(),
      source_display_name: values.filename.trim() || null,
      description: values.description.trim(),
      tags: values.tags.split(/[，,]/).map((tag) => tag.trim()).filter(Boolean),
      cover_color_override: values.color.trim() || null,
    })
    documents.value = documents.value.map((document) => (
      document.id === updatedDocument.id ? updatedDocument : document
    ))
    metadataEditorVisible.value = false
    ElMessage.success('图书元数据已保存')
  } catch (error) {
    console.warn('Failed to update PDF metadata:', error)
    dialogErrors.value['pdf-metadata'] = '保存图书元数据失败'
  } finally {
    metadataEditorSaving.value = false
  }
}

function folderStyle(folder: LibraryFolder) {
  const automaticThickness = Math.max(folder.min_thickness_mm ?? 4, 4 + folder.member_count * 0.8)
  const thickness = folder.fixed_thickness_mm ?? automaticThickness
  return {
    '--folder-width': `${Math.max(28, Math.min(100, Math.round(thickness * 3)))}px`,
    '--folder-color': folder.color_override || '#58718a',
  }
}

async function createFolderAtShelf(shelfIndex: number) {
  if (!selectedBookshelfId.value || !selectedBookshelfIsOwned.value) return
  try {
    const { value } = await ElMessageBox.prompt('资料夹用于收纳较薄的一批文件', '新建资料夹', {
      inputValue: '资料夹',
      confirmButtonText: '新建',
      cancelButtonText: '取消',
      inputValidator: (name) => name.trim() ? true : '请输入资料夹名称',
    })
    await createLibraryFolder(selectedBookshelfId.value, value.trim(), shelfIndex)
    await reloadFolders()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') ElMessage.error('新建资料夹失败')
  }
}

function handleShelfContextMenu(event: MouseEvent, shelfIndex: number, row: HTMLElement) {
  event.preventDefault()
  const clickedOnBookObject = event.composedPath().some((target) => (
    target instanceof Element
      && target.matches('.book-item, .book-group, .library-folder, .bookshelf-wall-site, .book-context-menu')
  ))
  if (clickedOnBookObject || !selectedBookshelfIsOwned.value) return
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
  shelfContextMenu.value = {
    shelfIndex,
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
    xRatio,
    yRatio,
  }
}

function createFolderFromShelfMenu() {
  const shelfIndex = shelfContextMenu.value?.shelfIndex
  closeContextMenus()
  if (shelfIndex == null) return
  void createFolderAtShelf(shelfIndex)
}

function openFolder(folder: LibraryFolder) {
  openedFolder.value = folder
  dialogErrors.value.folder = ''
  folderContentsVisible.value = true
}

function openFolderEditor(folder: LibraryFolder) {
  if (!selectedBookshelfIsOwned.value) {
    openFolder(folder)
    return
  }
  editingFolder.value = folder
  dialogErrors.value['folder-settings'] = ''
  folderEditorVisible.value = true
}

async function saveFolderEditor(settings: FolderSettings) {
  if (!selectedBookshelfIsOwned.value || !editingFolder.value || !settings.name.trim() || folderEditorSaving.value) return
  dialogErrors.value['folder-settings'] = ''
  folderEditorSaving.value = true
  try {
    await updateLibraryFolder(editingFolder.value.id, {
      name: settings.name.trim(),
      color_override: settings.color.trim() || null,
      min_thickness_mm: settings.minThickness ?? null,
      fixed_thickness_mm: settings.fixedThickness ?? null,
    })
    folderEditorVisible.value = false
    await reloadFolders()
  } catch (error) {
    dialogErrors.value['folder-settings'] = '保存资料夹失败'
  } finally {
    folderEditorSaving.value = false
  }
}

async function removeOpenedFolder() {
  const folder = openedFolder.value
  if (!selectedBookshelfIsOwned.value || !folder || folder.member_count > 0 || folderRemovalPending.value) return
  dialogErrors.value.folder = ''
  folderRemovalPending.value = true
  try {
    await deleteLibraryFolder(folder.id)
    folderContentsVisible.value = false
    await reloadFolders()
  } catch {
    dialogErrors.value.folder = '删除资料夹失败'
  } finally {
    folderRemovalPending.value = false
  }
}

async function takeBookOutOfFolder(document: PdfDocumentSummary) {
  const shelfIndex = openedFolder.value?.shelf_index ?? 0
  await movePdfToLibraryFolder(document.id, null, shelfIndex)
  await Promise.all([reloadDocuments({ silent: true }), reloadFolders()])
}

async function takeSkillBookOutOfFolder() {
  const catalog = skillBookCatalog.value
  if (!catalog || !openedFolder.value) return
  catalog.bookshelf_placement = await updateLocalSkillBookPlacement({
    bookshelf_id: selectedBookshelfId.value,
    shelf_index: openedFolder.value.shelf_index,
    position_index: openedFolder.value.position_index + 1,
    orientation: catalog.bookshelf_placement.orientation,
    folder_id: null,
  })
  skillBookCatalog.value = { ...catalog }
  await reloadFolders()
}

async function reloadFolders() {
  if (!selectedBookshelfId.value) {
    libraryFolders.value = []
    return
  }
  try {
    libraryFolders.value = await fetchLibraryFolders(selectedBookshelfId.value)
  } catch (error) {
    console.warn('Failed to load library folders:', error)
    libraryFolders.value = []
  }
}

function handleBookDragOver(pdfId: number, shelfIndex: number) {
  if (draggingPdfId.value == null || draggingPdfId.value === pdfId) {
    return
  }
  dragOverPdfId.value = pdfId
  dragOverShelfIndex.value = shelfIndex
}

function handleBookPointerDown(event: PointerEvent, pdfId: number) {
  if (event.button !== 0 || !selectedBookshelfIsOwned.value) {
    return
  }
  pointerDragPdfId = pdfId
  pointerStartX = event.clientX
  pointerStartY = event.clientY
  pointerMoved = false
  window.addEventListener('pointermove', handleBookPointerMove, { passive: false })
  window.addEventListener('pointerup', handleBookPointerUp)
  window.addEventListener('pointercancel', handleBookPointerCancel, { once: true })
  window.addEventListener('contextmenu', handleDragRotateContextMenu, { capture: true })
}

function handleDragRotateContextMenu(event: MouseEvent) {
  if (pointerDragPdfId == null || !pointerMoved) {
    return
  }
  event.preventDefault()
  event.stopPropagation()
  rotateBook(pointerDragPdfId)
}

function handleBookPointerMove(event: PointerEvent) {
  if (pointerDragPdfId == null) {
    return
  }
  if (!pointerMoved && Math.hypot(event.clientX - pointerStartX, event.clientY - pointerStartY) < 6) {
    return
  }
  pointerMoved = true
  draggingPdfId.value = pointerDragPdfId
  bookDragOffsetX.value = event.clientX - pointerStartX
  bookDragOffsetY.value = event.clientY - pointerStartY
  event.preventDefault()
  growBookshelfNearPointer(event)
  const target = document.elementFromPoint(event.clientX, event.clientY)
  const targetBook = target?.closest<HTMLElement>('.book-item')
  const targetShelf = target?.closest<HTMLElement>('.bookshelf-row')
  const shelfIndex = Number(targetShelf?.dataset.shelfIndex)
  if (!Number.isInteger(shelfIndex) || shelfIndex < 0) {
    dragOverPdfId.value = null
    dragOverShelfIndex.value = null
    return
  }
  const targetPdfId = Number(targetBook?.dataset.pdfId)
  if (Number.isInteger(targetPdfId) && targetPdfId !== pointerDragPdfId) {
    handleBookDragOver(targetPdfId, shelfIndex)
    dragOverPlacementKey.value = `book-${targetPdfId}`
  } else {
    handleShelfDragOver(shelfIndex)
    const targetGroupKey = target?.closest<HTMLElement>('.book-group')?.dataset.groupKey ?? null
    dragOverPlacementKey.value = targetGroupKey === `book-${pointerDragPdfId}` ? null : targetGroupKey
  }
}

function handleBookPointerUp(event: PointerEvent) {
  if (event.button !== 0) {
    return
  }
  window.removeEventListener('pointermove', handleBookPointerMove)
  window.removeEventListener('pointerup', handleBookPointerUp)
  window.removeEventListener('pointercancel', handleBookPointerCancel)
  window.removeEventListener('pointermove', handleLinuxDoBookPointerMove)
  window.removeEventListener('pointerup', handleLinuxDoBookPointerUp)
  window.removeEventListener('pointercancel', handleLinuxDoBookPointerCancel)
  window.removeEventListener('contextmenu', handleDragRotateContextMenu, { capture: true })
  if (pointerMoved) {
    event.preventDefault()
    suppressNextBookClick = true
    const hitFolder = document.elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>('.library-folder')
    const folderId = hitFolder?.dataset.folderId
    if (folderId && pointerDragPdfId != null) {
      const pdfId = pointerDragPdfId
      clearBookDragState()
      void movePdfToLibraryFolder(pdfId, folderId).then(async () => {
        await Promise.all([reloadDocuments({ silent: true }), reloadFolders()])
      }).catch(() => ElMessage.error('放入资料夹失败'))
    } else if (dragOverShelfIndex.value != null) {
      const shelfIndex = dragOverShelfIndex.value
      const beforePlacementKey = dragOverPlacementKey.value
      moveBookToShelf(shelfIndex, beforePlacementKey)
    } else {
      clearBookDragState()
    }
    setTimeout(() => {
      suppressNextBookClick = false
    }, 0)
  } else {
    clearBookDragState()
  }
  pointerDragPdfId = null
  pointerMoved = false
}

function handleBookPointerCancel() {
  window.removeEventListener('pointermove', handleBookPointerMove)
  window.removeEventListener('pointerup', handleBookPointerUp)
  window.removeEventListener('contextmenu', handleDragRotateContextMenu, { capture: true })
  pointerDragPdfId = null
  pointerMoved = false
  clearBookDragState()
}

function handleBookClick(event: MouseEvent, document: PdfDocumentSummary) {
  event.preventDefault()
  if (suppressNextBookClick) {
    return
  }
  openPdfReader(document)
}

function openPdfReader(document: PdfDocumentSummary) {
  void readerWorkspace.open({ kind: 'pdf', id: String(document.id), title: document.display_title || document.title, bookshelfId: selectedBookshelfId.value }).catch(() => undefined)
}

function structuredReadingLocation(document: PdfDocumentSummary) {
  return { name: 'PdfDocumentLibrary', query: {
    id: String(document.id), bookshelf: selectedBookshelfId.value, reading: 'structured', ui: '2',
  } }
}

function handleShelfDragOver(shelfIndex: number) {
  if (draggingPdfId.value == null) {
    return
  }
  dragOverPdfId.value = null
  dragOverShelfIndex.value = shelfIndex
  dragOverPlacementKey.value = null
}

function moveBookToShelf(shelfIndex: number, beforePlacementKey: string | null = null) {
  const pdfId = draggingPdfId.value
  if (pdfId == null) {
    return
  }
  movePlacementToShelf(`book-${pdfId}`, shelfIndex, beforePlacementKey)
}

function movePlacementToShelf(
  movingPlacementKey: string,
  shelfIndex: number,
  beforePlacementKey: string | null = null,
) {
  const rows = buildUnifiedLibraryLayoutRows()
  let movingItem: BookshelfPlacementItem | null = null
  for (const row of rows) {
    const itemIndex = row.findIndex((item) => item.key === movingPlacementKey)
    if (itemIndex >= 0) {
      movingItem = row.splice(itemIndex, 1)[0] ?? null
      break
    }
  }
  if (!movingItem) {
    clearBookDragState()
    return
  }
  while (rows.length <= shelfIndex) {
    rows.push([])
  }
  const targetRow = rows[shelfIndex]
  const targetIndex = beforePlacementKey == null
    ? targetRow.length
    : targetRow.findIndex((item) => item.key === beforePlacementKey)
  targetRow.splice(targetIndex >= 0 ? targetIndex : targetRow.length, 0, movingItem)

  clearBookDragState()
  applyUnifiedLibraryLayoutRows(rows)
}

function queueBookshelfLayoutSave(placements: PdfBookshelfPlacement[]) {
  if (!selectedBookshelfIsOwned.value) {
    return
  }
  layoutSaveQueue = layoutSaveQueue.then(async () => {
    try {
      await updatePdfBookshelfLayout(placements)
    } catch (error) {
      console.warn('Failed to save PDF bookshelf layout:', error)
      ElMessage.error('保存书柜位置失败，已恢复服务器布局')
      await reloadDocuments({ silent: true })
    }
  })
}

function queueUnifiedLibraryLayoutSave(items: LibraryBookshelfLayoutItem[]) {
  if (!selectedBookshelfIsOwned.value || !selectedBookshelfId.value) {
    return
  }
  const bookshelfId = selectedBookshelfId.value
  layoutSaveQueue = layoutSaveQueue.then(async () => {
    try {
      await updateLibraryBookshelfLayout(bookshelfId, items)
    } catch (error) {
      console.warn(
        'Failed to save unified library layout:',
        error,
        (error as { response?: { data?: unknown } })?.response?.data,
      )
      ElMessage.error('保存书柜位置失败，已恢复服务器布局')
      await Promise.all([
        reloadDocuments({ silent: true }),
        reloadSkillBookCatalog(),
        reloadLinuxDoBooks(),
        reloadFolders(),
      ])
    }
  })
}

function scheduleTitleRefresh() {
  if (titleRefreshTimer) {
    clearTimeout(titleRefreshTimer)
    titleRefreshTimer = null
  }
  if (!documents.value.some((document) => document.display_title_status === 'pending')) {
    return
  }
  titleRefreshTimer = setTimeout(() => {
    titleRefreshTimer = null
    void reloadDocuments({ silent: true })
  }, 4000)
}

async function reloadDocuments(options: { silent?: boolean } = {}) {
  const bookshelfId = selectedBookshelfId.value
  if (!bookshelfId) {
    documents.value = []
    return
  }
  const reloadSequence = ++documentReloadSequence
  if (!options.silent) {
    loading.value = true
  }
  try {
    const loadedDocuments = await fetchPdfDocuments(bookshelfId)
    if (reloadSequence !== documentReloadSequence || bookshelfId !== selectedBookshelfId.value) {
      return
    }
    documents.value = loadedDocuments
    ensureFacingCoverImages(documents.value)
    scheduleTitleRefresh()
  } catch (error) {
    console.warn('Failed to load PDF documents:', error)
    if (!options.silent) {
      ElMessage.error('加载馆藏失败')
    }
  } finally {
    if (!options.silent && reloadSequence === documentReloadSequence) {
      loading.value = false
    }
  }
}

function bookshelfSelectionStorageKey() {
  return `${PDF_LIBRARY_BOOKSHELF_KEY_PREFIX}.${currentUserId.value ?? 'anonymous'}`
}

async function reloadBookshelves() {
  const [mineResult, sharedResult] = await Promise.allSettled([
    fetchPdfBookshelves('mine'),
    fetchPdfBookshelves('shared'),
  ])
  if (mineResult.status === 'rejected') {
    throw mineResult.reason
  }
  const mine = mineResult.value
  const shared = sharedResult.status === 'fulfilled'
    ? sharedResult.value
    : sharedBookshelves.value
  if (sharedResult.status === 'rejected') {
    console.warn('Failed to refresh shared PDF bookshelves:', sharedResult.reason)
  }
  const loadedBookshelves = [...mine, ...shared]
  bookshelves.value = loadedBookshelves
  const savedBookshelfId = localStorage.getItem(bookshelfSelectionStorageKey()) ?? ''
  const preferredBookshelfId = selectedBookshelfId.value || savedBookshelfId
  selectedBookshelfId.value = loadedBookshelves.some(
    (bookshelf) => bookshelf.id === preferredBookshelfId,
  )
    ? preferredBookshelfId
    : mine[0]?.id ?? shared[0]?.id ?? ''
  if (selectedBookshelfId.value) {
    localStorage.setItem(bookshelfSelectionStorageKey(), selectedBookshelfId.value)
  }
  loadBookshelfCanvasExtent()
  loadWallSitePositions()
}

async function selectBookshelf(bookshelfId: string) {
  if (bookshelfId === selectedBookshelfId.value) {
    return
  }
  closeBookContextMenu()
  releaseBookCoverImages()
  selectedBookshelfId.value = bookshelfId
  localStorage.setItem(bookshelfSelectionStorageKey(), bookshelfId)
  loadBookshelfCanvasExtent()
  loadWallSitePositions()
  void nextTick(() => bookshelfScrollRef.value?.scrollTo({ left: 0, top: 0 }))
  await reloadSelectedBookshelfContents()
}

async function reloadSelectedBookshelfContents() {
  const bookshelfId = selectedBookshelfId.value
  if (!bookshelfId) {
    documents.value = []
    skillBookCatalog.value = null
    skillBookReadingState.value = null
    linuxDoBooks.value = []
    libraryFolders.value = []
    return
  }
  const reloadSequence = ++documentReloadSequence
  loading.value = true
  try {
    const [loadedDocuments, skillBookBundle, loadedLinuxDoBooks, loadedFolders] = await Promise.all([
      fetchPdfDocuments(bookshelfId),
      fetchSkillBookBundle(bookshelfId),
      fetchLinuxDoBooks(bookshelfId),
      fetchLibraryFolders(bookshelfId),
    ])
    if (reloadSequence !== documentReloadSequence || bookshelfId !== selectedBookshelfId.value) {
      return
    }
    documents.value = loadedDocuments
    skillBookCatalog.value = skillBookBundle.catalog
    skillBookReadingState.value = skillBookBundle.readingState
    linuxDoBooks.value = loadedLinuxDoBooks
    libraryFolders.value = loadedFolders
    ensureFacingCoverImages(loadedDocuments)
    scheduleTitleRefresh()
    syncRuanyfWeeklyCommonSiteUrl(loadedLinuxDoBooks)
  } catch (error) {
    if (reloadSequence === documentReloadSequence) {
      console.warn('Failed to load bookshelf metadata:', error)
      ElMessage.error('加载馆藏失败')
    }
  } finally {
    if (reloadSequence === documentReloadSequence) {
      loading.value = false
    }
  }
}

async function handleCreateBookshelf() {
  try {
    const { value } = await ElMessageBox.prompt('为新书柜命名', '新建书柜', {
      inputValue: '',
      confirmButtonText: '新建',
      cancelButtonText: '取消',
      inputValidator: (inputValue) => inputValue.trim() ? true : '请输入书柜名称',
    })
    const bookshelf = await createPdfBookshelf(value.trim())
    bookshelves.value = [...ownedBookshelves.value, bookshelf, ...sharedBookshelves.value]
    ElMessage.success(`已新建书柜“${bookshelf.name}”`)
  } catch (error) {
    if (error === 'cancel' || error === 'close') {
      return
    }
    console.warn('Failed to create PDF bookshelf:', error)
    ElMessage.error('新建书柜失败，请检查名称是否重复')
  }
}

function openBookshelfSettings(bookshelf: PdfLibraryBookshelf) {
  bookshelfSettingsId.value = bookshelf.id
  dialogErrors.value['shelf-settings'] = ''
  bookshelfSettingsVisible.value = true
}

async function saveBookshelfSettings(settings: ShelfSettings) {
  const name = settings.name.trim()
  const bookcase = bookshelves.value.find(shelf => shelf.id === bookshelfSettingsId.value)
  if (!name || !bookcase?.is_owned || bookshelfSettingsSaving.value) return
  dialogErrors.value['shelf-settings'] = ''
  bookshelfSettingsSaving.value = true
  try {
    const updated = await updatePdfBookshelf(bookshelfSettingsId.value, {
      name,
      logical_page_target_characters: settings.pageTarget,
      article_reading_mode: settings.readingMode,
    })
    const index = bookshelves.value.findIndex((item) => item.id === updated.id)
    if (index >= 0) {
      bookshelves.value[index] = updated
      bookshelves.value = [...bookshelves.value]
    }
    bookshelfSettingsVisible.value = false
    ElMessage.success('书柜设置已保存')
  } catch (error) {
    console.warn('Failed to update PDF bookshelf:', error)
    dialogErrors.value['shelf-settings'] = '保存失败，请检查书柜名称是否重复'
  } finally {
    bookshelfSettingsSaving.value = false
  }
}

function openContextBookReadingSettings() {
  const bookId = linuxDoBookContextMenu.value?.bookId
  const book = linuxDoBooks.value.find(item => item.id === bookId)
  closeBookContextMenu()
  if (!book || !selectedBookshelfIsOwned.value) return
  bookReadingSettingsBookId.value = book.id
  dialogErrors.value['reading-settings'] = ''
  bookReadingSettingsVisible.value = true
}

async function saveBookReadingSettings(mode: ArticleReadingModeOverride) {
  const book = linuxDoBooks.value.find(item => item.id === bookReadingSettingsBookId.value)
  if (!book || !selectedBookshelfIsOwned.value || bookReadingSettingsSaving.value) return
  dialogErrors.value['reading-settings'] = ''
  bookReadingSettingsSaving.value = true
  try {
    book.bookshelf_placement = await updateLinuxDoBookPlacement(book.id, {
      ...book.bookshelf_placement,
      article_reading_mode: mode === 'inherit' ? null : mode,
    })
    linuxDoBooks.value = [...linuxDoBooks.value]
    bookReadingSettingsVisible.value = false
    ElMessage.success('图书阅读方式已保存')
  } catch (error) {
    console.warn('Failed to update book reading mode:', error)
    dialogErrors.value['reading-settings'] = '保存图书阅读方式失败'
  } finally {
    bookReadingSettingsSaving.value = false
  }
}

function settingsContextBookshelf() {
  const bookshelfId = bookshelfContextMenu.value?.bookshelfId
  closeBookshelfContextMenu()
  const bookshelf = bookshelves.value.find((item) => item.id === bookshelfId)
  if (bookshelf) {
    openBookshelfSettings(bookshelf)
  }
}

function shareContextBookshelf() {
  const bookshelf = contextBookshelf.value
  closeBookshelfContextMenu()
  if (!bookshelf?.is_owned) return
  bookshelfShareBookshelf.value = bookshelf
  bookshelfShareVisible.value = true
}

async function leaveContextBookshelf() {
  const bookshelf = contextBookshelf.value
  closeBookshelfContextMenu()
  if (!bookshelf || bookshelf.is_owned) {
    return
  }
  try {
    await ElMessageBox.confirm(`不再查看 ${bookshelf.owner_username} 分享的“${bookshelf.name}”？`, '退出共享', {
      confirmButtonText: '退出',
      cancelButtonText: '取消',
    })
    await leaveSharedPdfBookshelf(bookshelf.id)
    const wasSelected = selectedBookshelfId.value === bookshelf.id
    await reloadBookshelves()
    if (wasSelected) {
      documents.value = []
      await reloadDocuments()
    }
    ElMessage.success('已退出共享书柜')
  } catch (error) {
    if (error === 'cancel' || error === 'close') {
      return
    }
    console.warn('Failed to leave shared bookshelf:', error)
    ElMessage.error('退出共享书柜失败')
  }
}

async function deleteContextBookshelf() {
  const bookshelf = contextBookshelf.value
  closeBookshelfContextMenu()
  if (!bookshelf || bookshelf.book_count !== 0 || bookshelf.folder_count !== 0) {
    return
  }
  try {
    await ElMessageBox.confirm(`确定删除空书柜“${bookshelf.name}”？`, '删除书柜', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
    await deletePdfBookshelf(bookshelf.id)
    const deletedSelectedBookshelf = bookshelf.id === selectedBookshelfId.value
    if (deletedSelectedBookshelf) {
      releaseBookCoverImages()
      documents.value = []
    }
    await reloadBookshelves()
    if (deletedSelectedBookshelf) {
      await reloadDocuments()
    }
    ElMessage.success('书柜已删除')
  } catch (error) {
    if (error === 'cancel' || error === 'close') {
      return
    }
    console.warn('Failed to delete PDF bookshelf:', error)
    ElMessage.error('删除失败，只能删除空书柜')
  }
}

function hasExternalFiles(event: DragEvent) {
  return Array.from(event.dataTransfer?.types ?? []).includes('Files')
}

function resolveExternalPdfDropTarget(event: DragEvent): ExternalPdfDropTarget | null {
  if (viewMode.value !== 'bookshelf') {
    return null
  }
  const hitElement = document.elementFromPoint(event.clientX, event.clientY)
  const targetShelf = hitElement?.closest<HTMLElement>('.bookshelf-row')
  const shelfIndex = Number(targetShelf?.dataset.shelfIndex)
  if (!targetShelf || !Number.isInteger(shelfIndex) || shelfIndex < 0) {
    return null
  }

  const groups = Array.from(targetShelf.querySelectorAll<HTMLElement>('.book-group'))
  // The horizontal coordinate selects the gap between physical book groups. This keeps
  // a horizontal stack intact instead of accidentally inserting into the middle of it.
  const nextGroup = groups.find((group) => event.clientX < group.getBoundingClientRect().left + group.getBoundingClientRect().width / 2)
  const nextBook = nextGroup?.querySelector<HTMLElement>('.book-item')
  const nextPdfId = Number(nextBook?.dataset.pdfId)
  return {
    shelfIndex,
    beforePdfId: Number.isInteger(nextPdfId) ? nextPdfId : null,
  }
}

function handleExternalFileDragEnter(event: DragEvent) {
  if (!selectedBookshelfIsOwned.value || !hasExternalFiles(event) || importingDroppedPdfs.value) {
    return
  }
  event.preventDefault()
  externalFileDragDepth += 1
  externalFileDragActive.value = true
  externalPdfDropTarget.value = resolveExternalPdfDropTarget(event)
}

function handleExternalFileDragOver(event: DragEvent) {
  if (!selectedBookshelfIsOwned.value || !hasExternalFiles(event) || importingDroppedPdfs.value) {
    return
  }
  event.preventDefault()
  growBookshelfNearPointer(event)
  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = 'copy'
  }
  externalFileDragActive.value = true
  externalPdfDropTarget.value = resolveExternalPdfDropTarget(event)
}

function handleExternalFileDragLeave() {
  if (!externalFileDragActive.value) {
    return
  }
  externalFileDragDepth = Math.max(0, externalFileDragDepth - 1)
  if (externalFileDragDepth === 0) {
    externalFileDragActive.value = false
    externalPdfDropTarget.value = null
  }
}

async function placeImportedLibraryItems(
  importedPlacementKeys: string[],
  target: ExternalPdfDropTarget,
) {
  const importedKeySet = new Set(importedPlacementKeys)
  const importedByKey = new Map<string, BookshelfPlacementItem>()
  const rows = buildUnifiedLibraryLayoutRows().map((row) => row.filter((item) => {
    if (!importedKeySet.has(item.key)) return true
    importedByKey.set(item.key, item)
    return false
  }))
  const importedItems = importedPlacementKeys
    .map((key) => importedByKey.get(key))
    .filter((item): item is BookshelfPlacementItem => Boolean(item))
  if (!importedItems.length) {
    return
  }

  while (rows.length <= target.shelfIndex) {
    rows.push([])
  }
  const targetRow = rows[target.shelfIndex]
  const beforeKey = target.beforePdfId == null ? null : `book-${target.beforePdfId}`
  const beforeIndex = beforeKey == null ? -1 : targetRow.findIndex((item) => item.key === beforeKey)
  targetRow.splice(beforeIndex >= 0 ? beforeIndex : targetRow.length, 0, ...importedItems)
  applyUnifiedLibraryLayoutRows(rows)
  await layoutSaveQueue
}

function isPdfImportFile(file: File) {
  return file.type.toLowerCase() === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')
}

function isElectronicBookImportFile(file: File) {
  return /\.(?:epub|html?|md|markdown|txt)$/i.test(file.name)
}

function isLibraryImportFile(file: File) {
  return isPdfImportFile(file) || isElectronicBookImportFile(file)
}

async function importBookFiles(
  bookFiles: File[],
  rejectedCount = 0,
  dropTarget: ExternalPdfDropTarget | null = null,
) {
  const bookshelfId = selectedBookshelfId.value
  if (!selectedBookshelfIsOwned.value) {
    ElMessage.warning('共享书柜为只读')
    return
  }
  if (!bookshelfId) {
    ElMessage.error('请先选择书柜')
    return
  }
  if (!bookFiles.length) {
    ElMessage.warning('请选择电子书文件')
    return
  }

  importingDroppedPdfs.value = true
  let uploadedCount = 0
  let placedCount = 0
  let failedCount = rejectedCount
  const importedPlacementKeys: string[] = []
  try {
    for (const file of bookFiles) {
      try {
        if (isPdfImportFile(file)) {
          const importedDocument = await uploadPdfDocument(file)
          try {
            await movePdfToBookshelf(importedDocument.id, bookshelfId)
            placedCount += 1
          } catch (error) {
            console.warn(`Uploaded PDF but failed to place it: ${file.name}`, error)
          }
          const placementKey = `book-${importedDocument.id}`
          if (!importedPlacementKeys.includes(placementKey)) importedPlacementKeys.push(placementKey)
        } else {
          const importedBook = await uploadElectronicBook(file, bookshelfId, dropTarget?.shelfIndex ?? 0)
          placedCount += 1
          const placementKey = `linux-do-book-${importedBook.id}`
          if (!importedPlacementKeys.includes(placementKey)) importedPlacementKeys.push(placementKey)
        }
        uploadedCount += 1
      } catch (error) {
        failedCount += 1
        console.warn(`Failed to import electronic book: ${file.name}`, error)
      }
    }
    if (uploadedCount === 0) {
      ElMessage.error(failedCount > 0 ? '电子书均导入失败' : '没有可导入的电子书')
      return
    }
    await reloadBookshelves()
    await Promise.all([reloadDocuments(), reloadLinuxDoBooks()])
    if (dropTarget && importedPlacementKeys.length) {
      try {
        await placeImportedLibraryItems(importedPlacementKeys, dropTarget)
      } catch (error) {
        console.warn('Failed to place imported books at drop target:', error)
        await Promise.all([reloadDocuments({ silent: true }), reloadLinuxDoBooks()])
        ElMessage.error('图书已导入，但保存落点失败')
        return
      }
    }
    const placementFailedCount = uploadedCount - placedCount
    if (failedCount === 0 && placementFailedCount === 0) {
      ElMessage.success(`已导入 ${uploadedCount} 本图书`)
    } else if (placementFailedCount > 0) {
      ElMessage.warning(`已上传 ${uploadedCount} 本，其中 ${placementFailedCount} 本暂未放入目标书柜`)
    } else {
      ElMessage.warning(`已导入 ${uploadedCount} 本，${failedCount} 个文件上传失败`)
    }
  } catch (error) {
    console.warn('Failed to refresh library after dropped PDF import:', error)
    ElMessage.error(`已上传 ${uploadedCount} 本，但刷新本人书柜失败，请重新打开页面`)
  } finally {
    importingDroppedPdfs.value = false
  }
}

async function handleExternalFileDrop(event: DragEvent) {
  if (!selectedBookshelfIsOwned.value || !hasExternalFiles(event) || importingDroppedPdfs.value) {
    return
  }
  event.preventDefault()
  const dropTarget = resolveExternalPdfDropTarget(event)
  externalFileDragDepth = 0
  externalFileDragActive.value = false
  externalPdfDropTarget.value = null

  const droppedFiles = Array.from(event.dataTransfer?.files ?? [])
  const bookFiles = droppedFiles.filter(isLibraryImportFile)
  if (!bookFiles.length) {
    ElMessage.warning('支持 PDF、EPUB、HTML、Markdown 和 TXT')
    return
  }
  await importBookFiles(bookFiles, droppedFiles.length - bookFiles.length, dropTarget)
}

async function initializeLibraryPage() {
  // Resource requests carry the session; profile loading runs independently in main.ts.
  try {
    await reloadBookshelves()
    await reloadSelectedBookshelfContents()
  } catch (error) {
    console.warn('Failed to initialize PDF library:', error)
    ElMessage.error('加载图书馆失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  restoreViewMode()
  loadBookshelfWallSites()
  window.addEventListener('storage', handleCommonSitesStorage)
  window.addEventListener('pointerdown', closeContextMenus)
  window.addEventListener('keydown', handleContextMenuKeydown)
  void initializeLibraryPage()
})

onBeforeUnmount(() => {
  if (titleRefreshTimer) {
    clearTimeout(titleRefreshTimer)
  }
  window.removeEventListener('pointermove', handleBookPointerMove)
  window.removeEventListener('pointerup', handleBookPointerUp)
  window.removeEventListener('pointercancel', handleBookPointerCancel)
  window.removeEventListener('contextmenu', handleDragRotateContextMenu, { capture: true })
  window.removeEventListener('pointerdown', closeContextMenus)
  window.removeEventListener('keydown', handleContextMenuKeydown)
  window.removeEventListener('storage', handleCommonSitesStorage)
  finishWallSitePointerInteraction()
  finishWallSelection()
  releaseBookCoverImages()
  releaseCommonSiteIconUrls()
})

function setBookshelfScroller(element: HTMLElement | null) {
  bookshelfScrollRef.value = element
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
    const book = skillBookCatalog.value
    return [{
      kind: 'book', key: group.key, style: skillBookSpineStyle.value, tooltip: skillBookTooltip(),
      className: ['book-item skill-book-item', dynamicBookOrientationClass(book?.bookshelf_placement.orientation),
        draggingSkillBook.value && 'dragging'].filter(Boolean).join(' '),
      title: [{ text: '本地' }, { text: 'Skill', compact: true }, { text: '手册' }],
      author: bookAuthorWithYear(book?.author, book?.start_date), year: bookStartYear(book?.start_date),
      bookmarked: Boolean(skillBookReadingState.value?.updated_at),
      onPointerDown: handleSkillBookPointerDown, onClick: openSkillBookReader, onContext: openSkillBookContextMenu,
    }]
  }
  if (group.kind === 'linux-do-book' && ebook) return [{
    kind: 'book', key: group.key, style: linuxDoBookSpineStyle(ebook), tooltip: linuxDoBookTooltip(ebook),
    className: ['book-item skill-book-item linux-do-book-item', dynamicBookOrientationClass(ebook.bookshelf_placement.orientation),
      draggingLinuxDoBookId.value === ebook.id && 'dragging'].filter(Boolean).join(' '),
    title: galleryTitle(verticalTitleSegments(ebook.title.replace(/\s+/g, ''))),
    author: bookAuthorWithYear(ebook.author, ebook.start_date), year: bookStartYear(ebook.start_date),
    bookmarked: Boolean(ebook.reading_state?.updated_at),
    onPointerDown: event => handleLinuxDoBookPointerDown(event, ebook.id),
    onClick: event => handleLinuxDoBookClick(event, ebook.id), onContext: event => openLinuxDoBookContextMenu(event, ebook.id),
  }]
  if (group.kind === 'folder' || group.kind === 'linux-do-book') return []
  return group.documents.map(document => ({
    kind: 'book', key: `book-${document.id}`, pdfId: document.id,
    style: bookSpineStyle(document), tone: spineTone(document), tooltip: bookTooltip(document),
    className: ['book-item', bookOrientationClass(document),
      externalFileDragActive.value && externalPdfDropTarget.value?.beforePdfId === document.id && 'insert-before',
      draggingPdfId.value === document.id && 'dragging', bookCoverImageUrls.value.has(document.id) && 'has-cover-image']
      .filter(Boolean).join(' '),
    title: galleryTitle(bookSpineDisplayTitleSegments(document)), qualifier: bookSpineQualifier(document),
    author: bookAuthorWithYear(document.display_author, document.start_date), year: bookStartYear(document.start_date),
    bookmarked: hasReadingBookmark(document), onPointerDown: event => handleBookPointerDown(event, document.id),
    onClick: event => handleBookClick(event, document), onContext: event => openBookContextMenu(event, document.id),
  }))
}

const galleryModel = computed<BookshelfGalleryModel>(() => ({
  style: bookshelfGridStyle.value,
  onScroll: handleBookshelfScroll,
  onRowPointerDown: handleWallSelectionPointerDown,
  onRowContext: handleShelfContextMenu,
  rows: bookshelfDisplayRows.value.map((row, index) => {
    const sites = selectedBookshelfIsOwned.value ? wallSitesForShelf(index) : []
    const align = selectedWallSitesForShelf(index).length >= 2
    return {
      index,
      groups: row.map(group => ({
        key: group.key, position: bookshelfGroupPosition(group), stacked: group.kind === 'horizontal-stack',
        insertBefore: bookshelfGroupContainsPlacementKey(group, dragOverPlacementKey.value), items: galleryItems(group),
      })),
      dragTarget: (dragOverShelfIndex.value === index && dragOverPdfId.value == null)
        || Boolean(externalFileDragActive.value && externalPdfDropTarget.value?.shelfIndex === index),
      dropEnd: dragOverShelfIndex.value === index && dragOverPlacementKey.value == null
        && (draggingPdfId.value != null || draggingLinuxDoBookId.value != null || draggingSkillBook.value),
      wall: sites.length ? {
        marquee: wallSiteMarqueeStyle(index) || undefined,
        toolbar: align ? { style: wallSiteSelectionToolbarStyle(index) || undefined, align: () => standardizeSelectedWallSites(index) } : undefined,
        sites: sites.map(site => ({
          id: site.id, title: site.title, url: site.url, tooltip: site.description?.trim() || undefined,
          icon: commonSiteIconUrl(site) || undefined, fallback: commonSiteFallbackLabel(site), style: wallSiteStyle(site),
          dragging: draggingWallSiteId.value === site.id, selected: selectedWallSiteIds.value.includes(site.id),
          onClick: event => handleWallSiteClick(event, site.id), onPointerDown: event => handleWallSitePointerDown(event, site.id),
          onContext: event => openWallSiteEditor(event, site), onIconError: () => handleCommonSiteIconError(site),
        })),
      } : undefined,
    }
  }),
}))

function catalogTab(bookshelf: PdfLibraryBookshelf, shared = false) {
  return {
    id: bookshelf.id,
    title: shared ? `${bookshelf.owner_username}/${bookshelf.name}` : bookshelf.name,
    tooltip: shared
      ? `${bookshelf.owner_username} 分享的“${bookshelf.name}”（${bookshelf.book_count} 本）`
      : `${bookshelf.name}（${bookshelf.book_count} 本）`,
    active: bookshelf.id === selectedBookshelfId.value,
    onSelect: () => selectBookshelf(bookshelf.id),
    onContext: (event: MouseEvent) => openBookshelfContextMenu(event, bookshelf.id),
  }
}

const catalogBody = computed<BookshelfCatalogModel['body']>(() => {
  if (viewMode.value === 'structured') return {
    kind: 'structured', loading: loading.value,
    links: filteredDocuments.value.map(document => {
      const target = structuredReadingLocation(document)
      return {
        key: String(document.id), title: document.display_title || document.title, author: document.display_author,
        href: router.resolve(target).href, onOpen: () => { void router.push(target) },
      }
    }),
  }
  if (viewMode.value === 'bookshelf' && selectedBookshelfId.value) {
    return { kind: 'gallery', gallery: galleryModel.value, setScroller: setBookshelfScroller }
  }
  if (!hasVisibleLibraryItems.value) return {
    kind: 'empty', description: documents.value.length || skillBookCatalog.value ? '没有匹配的图书' : '暂无藏书',
  }
  const rows: Extract<BookshelfCatalogModel['body'], { kind: 'list' }>['rows'] = filteredLinuxDoBooks.value.map(book => ({
    key: `ebook-${book.id}`, title: book.title,
    role: selectedBookshelfIsOwned.value ? '可管理' : '只读', location: '-', size: '-', updated: formatDateTime(book.updated_at),
    onOpen: () => openLinuxDoBookReader(book.id),
    onContext: event => openLinuxDoBookContextMenu(event, book.id),
  }))
  const skill = skillBookCatalog.value
  const state = skillBookReadingState.value
  if (showLocalSkillBook.value && skill) rows.push({
    key: 'local-skill-book', title: skill.title, role: accessRoleLabel(skill.access_role),
    location: state?.updated_at ? `第 ${state.current_page} 页` : '-', size: '-', updated: formatDateTime(skill.updated_at),
    onOpen: openSkillBookReader, onContext: openSkillBookContextMenu,
  })
  for (const book of filteredDocuments.value) rows.push({
    key: `pdf-${book.id}`, title: book.display_title, tooltip: book.source_absolute_path || book.title, href: resolvePdfHref(book.id),
    role: accessRoleLabel(book.access?.role), location: formatCurrentPage(book), size: formatFileSize(book.size_bytes),
    updated: formatDateTime(book.updated_at), onOpen: event => handleBookClick(event, book),
    onContext: event => openBookContextMenu(event, book.id),
  })
  return { kind: 'list', rows }
})

const catalogMenus = computed<ShelfMenu[]>(() => {
  const menus: ShelfMenu[] = []
  const add = (key: string, point: { x: number; y: number }, actions: ShelfMenu['actions']) => {
    menus.push({ key, x: point.x, y: point.y, actions })
  }
  const bookshelfMenu = bookshelfContextMenu.value
  const bookshelf = contextBookshelf.value
  if (bookshelfMenu) {
    const actions: ShelfMenu['actions'] = bookshelf?.is_owned
      ? [{ label: '书柜设置', run: settingsContextBookshelf }, { label: '分享', run: shareContextBookshelf }]
      : [{ label: '退出共享', run: leaveContextBookshelf }]
    if (bookshelf?.is_owned && bookshelf.book_count === 0 && bookshelf.folder_count === 0) {
      actions.push({ label: '删除书柜', run: deleteContextBookshelf, danger: true, separated: true })
    }
    add('bookshelf', bookshelfMenu, actions)
  }
  const shelfMenu = shelfContextMenu.value
  if (shelfMenu) add('shelf', shelfMenu, [
    { label: '新建文件夹', run: createFolderFromShelfMenu }, { label: '新建网站链接', run: openNewWallSiteEditor },
  ])
  const skill = skillBookCatalog.value
  const skillMenu = skillBookContextMenu.value
  if (skillMenu && skill) {
    const bookshelfId = selectedBookshelfId.value
    const actions: ShelfMenu['actions'] = [{
      label: '下载供离线阅读', run: () => openOfflineDownload({ kind: 'skill', id: skill.asset_id, bookshelfId }),
    }]
    if (skill.is_owned) actions.push(
      { label: '编辑元数据', run: openSkillBookMetadataEditor }, { label: '旋转', run: rotateContextSkillBook },
      { label: '删除图书', run: deleteContextSkillBook, danger: true, separated: true },
    )
    add('skill', skillMenu, actions)
  }
  const ebookMenu = linuxDoBookContextMenu.value
  const owned = selectedBookshelfIsOwned.value
  if (ebookMenu) {
    const actions: ShelfMenu['actions'] = [
      { label: '下载供离线阅读', run: () => openOfflineDownload({ kind: 'ebook', id: ebookMenu.bookId }) },
      { label: '编辑元数据', run: openLinuxDoBookMetadataEditor },
    ]
    if (owned) actions.push(
      { label: '阅读方式', run: openContextBookReadingSettings }, { label: '旋转', run: rotateContextLinuxDoBook },
    )
    actions.push({ label: '删除图书', run: deleteContextLinuxDoBook, danger: true, separated: true })
    add('ebook', ebookMenu, actions)
  }
  const pdfMenu = bookContextMenu.value
  if (pdfMenu) {
    const pdf = documents.value.find(book => book.id === pdfMenu.pdfId)
    const actions: ShelfMenu['actions'] = [{
      label: '下载供离线阅读', run: () => openOfflineDownload({ kind: 'pdf', id: String(pdfMenu.pdfId) }),
    }]
    if (!owned) actions.push({ label: '复制到我的书柜', run: openCopyBookDialog })
    if (pdf && canEditBookMetadata(pdf)) actions.push({ label: '编辑元数据', run: openMetadataEditorFromContext })
    if (owned) actions.push({ label: '旋转', run: rotateContextBook })
    if (pdf && canDeleteBook(pdf)) actions.push({ label: '删除图书', run: deleteContextBook, danger: true, separated: true })
    add('pdf', pdfMenu, actions)
  }
  return menus
})

const catalogDialogs = computed<BookshelfDialogModel[]>(() => {
  if (!readerWorkspace.shelfActive) return []
  const dialogs: BookshelfDialogModel[] = []
  const target = offlineDownloadTarget.value
  if (offlineDownloadVisible.value && target) dialogs.push({
    kind: 'offline', target, onClose: () => { offlineDownloadVisible.value = false },
  })
  const pdf = deleteBookDialogDocument.value
  if (deleteBookDialogVisible.value && pdf) dialogs.push({
    kind: 'delete', title: pdf.display_title, shelf: deleteBookDialogBookshelfName.value,
    busy: deleteBookDialogSaving.value, error: dialogErrors.value.delete, canDeleteOriginal: canDeleteBookOriginalFile.value,
    removeReference: deleteBookReference, removeOriginal: deleteBookOriginalFile,
    onClose: () => { deleteBookDialogVisible.value = false },
  })
  if (copyBookVisible.value) dialogs.push({
    kind: 'copy', shelves: ownedBookshelves.value, busy: copyBookSaving.value, error: dialogErrors.value.copy,
    save: saveCopyBook, onClose: () => { copyBookVisible.value = false },
  })
  const folder = openedFolder.value
  const owned = selectedBookshelfIsOwned.value
  if (folderContentsVisible.value && folder) {
    const items: Extract<BookshelfDialogModel, { kind: 'folder' }>['items'] = openedFolderDocuments.value.map(book => ({
      id: `pdf-${book.id}`, title: book.display_title, open: event => handleBookClick(event, book),
      takeOut: owned ? () => takeBookOutOfFolder(book) : undefined,
    }))
    const skill = skillBookCatalog.value
    if (skill?.bookshelf_placement.folder_id === folder.id) items.unshift({
      id: 'skill', title: skill.title, open: openSkillBookReader, takeOut: owned ? takeSkillBookOutOfFolder : undefined,
    })
    dialogs.push({
      kind: 'folder', name: folder.name, items, remove: owned && folder.member_count === 0 ? removeOpenedFolder : undefined,
      busy: folderRemovalPending.value, error: dialogErrors.value.folder,
      onClose: () => { folderContentsVisible.value = false },
    })
  }
  if (folderEditorVisible.value && editingFolder.value) dialogs.push({
    kind: 'folder-settings', folder: editingFolder.value, busy: folderEditorSaving.value, error: dialogErrors.value['folder-settings'],
    save: saveFolderEditor, onClose: () => { folderEditorVisible.value = false },
  })
  const shelf = bookshelves.value.find(shelf => shelf.id === bookshelfSettingsId.value)
  if (bookshelfSettingsVisible.value && shelf?.is_owned) dialogs.push({
    kind: 'shelf-settings', shelf, busy: bookshelfSettingsSaving.value, error: dialogErrors.value['shelf-settings'],
    save: saveBookshelfSettings, onClose: () => { bookshelfSettingsVisible.value = false },
  })
  const ebook = linuxDoBooks.value.find(book => book.id === bookReadingSettingsBookId.value)
  if (bookReadingSettingsVisible.value && ebook && owned) dialogs.push({
    kind: 'reading-settings', title: ebook.title, mode: ebook.bookshelf_placement.article_reading_mode ?? 'inherit',
    busy: bookReadingSettingsSaving.value, error: dialogErrors.value['reading-settings'],
    save: saveBookReadingSettings, onClose: () => { bookReadingSettingsVisible.value = false },
  })
  const shareShelf = bookshelfShareBookshelf.value
  if (bookshelfShareVisible.value && shareShelf?.is_owned) dialogs.push({
    kind: 'shelf-share', shelf: shareShelf, onClose: () => { bookshelfShareVisible.value = false },
    onSaved: () => { bookshelfShareVisible.value = false; ElMessage.success('书柜分享已更新') },
  })
  if (wallSiteEditorVisible.value && owned) {
    const id = wallSiteEditorId.value
    dialogs.push({
      kind: 'site', site: wallSiteInitial.value, editing: id != null, icon: id ? commonSiteIconUrls.value[id] : undefined,
      save: saveWallSiteEditor, onClose: () => { wallSiteEditorVisible.value = false },
    })
  }
  const editedPdf = documents.value.find(book => book.id === metadataEditorPdfId.value)
  if (metadataEditorVisible.value && editedPdf && canEditBookMetadata(editedPdf)) dialogs.push({
    kind: 'pdf-metadata', book: editedPdf, busy: metadataEditorSaving.value, error: dialogErrors.value['pdf-metadata'],
    save: saveMetadataEditor, onClose: () => { metadataEditorVisible.value = false },
  })
  const editedEbook = linuxDoBooks.value.find(book => book.id === linuxDoBookMetadataId.value)
  if (linuxDoBookMetadataVisible.value && editedEbook) dialogs.push({
    kind: 'ebook-metadata', book: editedEbook, busy: linuxDoBookMetadataSaving.value, error: dialogErrors.value['ebook-metadata'],
    save: saveLinuxDoBookMetadata, onClose: () => { linuxDoBookMetadataVisible.value = false },
  })
  const skillBook = skillBookCatalog.value
  if (skillBookMetadataVisible.value && skillBook?.is_owned) dialogs.push({
    kind: 'skill-metadata', book: skillBook, busy: skillBookMetadataSaving.value, error: dialogErrors.value['skill-metadata'],
    save: saveSkillBookMetadata, onClose: () => { skillBookMetadataVisible.value = false },
  })
  return dialogs
})


const catalogModel = computed<BookshelfCatalogModel>(() => ({
  mode: viewMode.value, search: searchText.value,
  owned: ownedBookshelves.value.map(bookshelf => catalogTab(bookshelf)),
  shared: sharedBookshelves.value.map(bookshelf => catalogTab(bookshelf, true)),
  menus: catalogMenus.value, dialogs: catalogDialogs.value, body: catalogBody.value,
  dropLabel: externalFileDragActive.value ? externalDropShelfLabel.value : undefined,
  onSearch: search => { searchText.value = search },
  onSetMode: setViewMode, onCreateShelf: handleCreateBookshelf,
  onFileDragEnter: handleExternalFileDragEnter, onFileDragOver: handleExternalFileDragOver,
  onFileDragLeave: handleExternalFileDragLeave, onFileDrop: handleExternalFileDrop,
}))
</script>

<template>
  <div class="pdf-library-page library-reader-theme-dialog" :class="libraryReaderThemeClass" v-loading="loading || importingDroppedPdfs">
    <BookshelfCatalogHost :model="catalogModel" />

  </div>
</template>

<style scoped>
.pdf-library-page {
  --el-color-primary: var(--reader-active-text);
  --el-color-primary-light-3: color-mix(in srgb, var(--reader-active-text) 70%, var(--reader-content));
  --el-color-primary-light-5: color-mix(in srgb, var(--reader-active-text) 50%, var(--reader-content));
  --el-color-primary-light-7: var(--reader-active);
  --el-color-primary-light-8: var(--reader-hover);
  --el-color-primary-light-9: var(--reader-panel);
  --el-fill-color-blank: var(--reader-content);
  --el-fill-color-light: var(--reader-panel);
  --el-text-color-placeholder: var(--reader-muted);
  --el-text-color-secondary: var(--reader-muted);
  --el-mask-color: color-mix(in srgb, var(--reader-surface) 85%, transparent);
}

.pdf-library-page {
  /* 墙面与层板从同一阅读主题派生，保留层次而不再固定为木色。 */
  --shelf-wall: color-mix(in srgb, var(--reader-content) 65%, var(--reader-panel));
  --shelf-board: color-mix(in srgb, var(--reader-border) 75%, var(--reader-muted));
  color: var(--reader-text);
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  padding: 16px 18px;
  background: var(--reader-surface);
  overflow: hidden;
  gap: 14px;
}

@media (max-width: 760px) {
  .pdf-library-page {
    padding: 12px;
  }


}
</style>
