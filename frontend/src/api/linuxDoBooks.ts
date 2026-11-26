import api from './index'

// 整本正文和内嵌资源可能达数 MB，公网或安全浏览器的传输可能超过默认 30 秒。
const EBOOK_READ_TIMEOUT_MS = 60_000

export interface EbookSourceSyncReport {
  revision: string
  checked: number
  updated: string[]
  added: string[]
  unchanged: string[]
  conflicts: Array<{ chapter_id: string; reason: string }>
  errors: Record<string, string>
}

export async function syncEbookSource(bookId: string, mode: 'preview' | 'apply', revision: string, signal?: AbortSignal) {
  const response = await api.post<EbookSourceSyncReport>(`/linux-do-books/${encodeURIComponent(bookId)}/source-sync`, { mode, revision }, { timeout: 180000, signal })
  return response.data
}

export interface LinuxDoBookTocItem {
  title: string
  number: string
  level: number
  anchor: string
  parent_anchor: string | null
  source_post_number: number | null
  inferred: boolean
}

export interface LinuxDoBookPlacement {
  bookshelf_id: string
  shelf_index: number
  position_index: number
  orientation: 'spine_vertical' | 'spine_horizontal' | 'cover_front'
  folder_id: string | null
  article_reading_mode?: 'scroll' | 'paginated' | null
}

export interface LinuxDoBookSummary {
  id: string
  topic_id: number
  title: string
  author: string
  start_date: string
  source_url: string
  book_kind: string
  format: string
  original_filename: string
  cover_color: string
  revision: string
  toc_count: number
  post_count: number
  selected_reply_count: number
  estimated_page_count: number
  imported_at: number
  updated_at: number
  latest_issue: number | null
  capabilities: {
    can_annotate: boolean
    can_edit_content: boolean
    edit_mode: 'html' | 'source' | null
    source_policy: 'owned' | 'derived' | 'external'
  }
  bookshelf_placement: LinuxDoBookPlacement
  reading_state: LinuxDoBookReadingState | null
}

export interface LinuxDoBookContent extends LinuxDoBookSummary {
  content_html: string
  content_markdown: string
  toc: LinuxDoBookTocItem[]
}

export interface LinuxDoBookReadingState {
  book_id: string
  chapter_id: string
  character_offset: number
  chapter_revision: string
  current_page: number
  page_count: number
  updated_at: number | null
}

export interface EditableEbookSource {
  content: string
  revision: string
  format: 'html' | 'markdown' | 'text'
  filename: string
}

export async function importLinuxDoBook(url: string, bookshelfId?: string) {
  const response = await api.post<LinuxDoBookSummary>('/linux-do-books/import', {
    url,
    bookshelf_id: bookshelfId || null,
  }, { timeout: 120_000 })
  return response.data
}

export async function uploadElectronicBook(file: File, bookshelfId: string, shelfIndex = 0, signal?: AbortSignal) {
  const payload = new FormData()
  payload.append('file', file, file.name)
  payload.append('bookshelf_id', bookshelfId)
  payload.append('shelf_index', String(shelfIndex))
  const response = await api.post<LinuxDoBookSummary>('/linux-do-books/upload', payload, {
    timeout: 10 * 60 * 1000,
    signal,
  })
  return response.data
}

export async function fetchElectronicBookResource(resourceUrl: string, signal?: AbortSignal) {
  const apiPath = resourceUrl.startsWith('/api/') ? resourceUrl.slice(4) : resourceUrl
  const response = await api.get<Blob>(apiPath, { responseType: 'blob', timeout: EBOOK_READ_TIMEOUT_MS, signal })
  return response.data
}

export async function fetchLinuxDoBooks(bookshelfId?: string, signal?: AbortSignal) {
  const response = await api.get<LinuxDoBookSummary[]>('/linux-do-books', {
    params: bookshelfId ? { bookshelf_id: bookshelfId } : undefined,
    signal,
  })
  return response.data
}

export async function fetchLinuxDoBook(bookId: string, signal?: AbortSignal) {
  const response = await api.get<LinuxDoBookContent>(`/linux-do-books/${encodeURIComponent(bookId)}`, {
    timeout: EBOOK_READ_TIMEOUT_MS, signal,
  })
  return response.data
}

export async function updateHtmlBookArticle(
  bookId: string,
  articleId: string,
  payload: { content_html: string; revision: string },
  signal?: AbortSignal,
) {
  const response = await api.put<LinuxDoBookContent>(
    `/linux-do-books/${encodeURIComponent(bookId)}/articles/${encodeURIComponent(articleId)}`,
    payload,
    { signal },
  )
  return response.data
}

export async function fetchEditableEbookSource(bookId: string, signal?: AbortSignal) {
  const response = await api.get<EditableEbookSource>(
    `/linux-do-books/${encodeURIComponent(bookId)}/source`,
    { signal },
  )
  return response.data
}

export async function updateEditableEbookSource(
  bookId: string,
  payload: Pick<EditableEbookSource, 'content' | 'revision'>,
  signal?: AbortSignal,
) {
  const response = await api.put<LinuxDoBookContent>(
    `/linux-do-books/${encodeURIComponent(bookId)}/source`,
    payload,
    { signal },
  )
  return response.data
}

export async function updateLinuxDoBookPlacement(bookId: string, payload: LinuxDoBookPlacement, signal?: AbortSignal) {
  const response = await api.put<LinuxDoBookPlacement>(
    `/linux-do-books/${encodeURIComponent(bookId)}/placement`,
    payload,
    { signal },
  )
  return response.data
}

export async function updateLinuxDoBookMetadata(
  bookId: string,
  payload: Pick<LinuxDoBookSummary, 'title' | 'author' | 'start_date' | 'cover_color'>,
) {
  const response = await api.put<LinuxDoBookSummary>(
    `/linux-do-books/${encodeURIComponent(bookId)}/metadata`,
    payload,
  )
  return response.data
}

export async function deleteLinuxDoBook(bookId: string) {
  await api.delete(`/linux-do-books/${encodeURIComponent(bookId)}`)
}

export async function fetchLinuxDoBookReadingState(bookId: string, signal?: AbortSignal) {
  const response = await api.get<LinuxDoBookReadingState>(
    `/linux-do-books/${encodeURIComponent(bookId)}/reading-state`,
    { timeout: EBOOK_READ_TIMEOUT_MS, signal },
  )
  return response.data
}

export async function updateLinuxDoBookReadingState(
  bookId: string,
  payload: Pick<
    LinuxDoBookReadingState,
    'chapter_id' | 'character_offset' | 'chapter_revision' | 'current_page' | 'page_count'
  >,
) {
  const response = await api.put<LinuxDoBookReadingState>(
    `/linux-do-books/${encodeURIComponent(bookId)}/reading-state`,
    payload,
  )
  return response.data
}
