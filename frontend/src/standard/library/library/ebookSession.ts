import axios from 'axios'
import type { RichTextDocument } from '@/components/rich-text/document'
import { extractRichTextOutline } from '@/components/rich-text/document'
import { errorMessage } from '@/api/httpErrors'
import {
  fetchEditableEbookSource, fetchElectronicBookResource, fetchLinuxDoBook, fetchLinuxDoBookReadingState,
  syncEbookSource, updateEditableEbookSource, updateHtmlBookArticle, updateLinuxDoBookReadingState,
  type EbookSourceSyncReport, type LinuxDoBookContent, type LinuxDoBookTocItem,
} from '@/api/linuxDoBooks'
import { MAX_READER_FONT_SIZE, MIN_READER_FONT_SIZE } from '@/features/reader/readerThemeOptions'
import { indexEbook } from './ebookContentIndex'
import { highlightEbookMatches, type EbookSearchHit } from './ebookFullText'
import { EBOOK_PAGE_GAP, EBOOK_PAGE_MAX_WIDTH, ebookCharacterPage, ebookElementPage, ebookPageCount,
  measureEbookPages, scrollEbookToCharacter, visibleEbookCharacter } from './ebookPageGeometry'
import { firstTocArticle, withTocGroups } from './readerTree'
import { spreadStart } from './readerSpread'
import { readerFileTitle } from './readerFileTitle'
import type { ReaderContextMenuActions } from './readerMenuRequest'

const fontKey = 'codeyun.library.reader-font-size'
const emptyIndex: ReturnType<typeof indexEbook> = { articleHtml: {}, estimatedPages: {}, toc: [], corpus: [] }
const defaultGeometry = { width: EBOOK_PAGE_MAX_WIDTH, height: 640, inset: 24, step: EBOOK_PAGE_MAX_WIDTH + EBOOK_PAGE_GAP }
const emptyChapter = { anchor: '', title: '', text: '', outline: [] as ReturnType<typeof extractRichTextOutline>,
  document: null as RichTextDocument | null }
type Draft = { kind: 'article'; id: string; value: string } |
  { kind: 'source'; value: string; revision: string; filename: string }
type Layout = { active: boolean; immersive: boolean; columns: number; readingMaxWidth: number; paginated: boolean }

function readFontSize() {
  try {
    const value = Number.parseInt(localStorage.getItem(fontKey) || '', 10)
    if (Number.isFinite(value)) return Math.min(MAX_READER_FONT_SIZE, Math.max(MIN_READER_FONT_SIZE, value))
  } catch { /* Stored preferences may be unavailable. */ }
  return 15
}

function orderedToc(toc: LinuxDoBookTocItem[], title: string) {
  if (!/科技爱好者周刊|科技周刊摘抄/.test(title)) return toc
  const anchors = new Set(toc.map(item => item.anchor))
  const children = new Map<string, LinuxDoBookTocItem[]>()
  const roots: LinuxDoBookTocItem[] = []
  for (const item of toc) {
    if (!item.parent_anchor || !anchors.has(item.parent_anchor)) { roots.push(item); continue }
    const siblings = children.get(item.parent_anchor) ?? []
    siblings.push(item)
    children.set(item.parent_anchor, siblings)
  }
  const issue = (item: LinuxDoBookTocItem) => Number(item.title.match(/^\s*(\d+)\b/)?.[1] ?? 0)
  const ordered: LinuxDoBookTocItem[] = []
  const seen = new Set<string>()
  function append(item: LinuxDoBookTocItem) {
    if (seen.has(item.anchor)) return
    seen.add(item.anchor)
    ordered.push(item)
    children.get(item.anchor)?.forEach(append)
  }
  roots.sort((a, b) => issue(b) - issue(a)).forEach(append)
  toc.forEach(append)
  return ordered
}

function blobAsDataUrl(blob: Blob) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
}

// Wait for React to commit the chapter or page geometry, then for WebKit to lay
// out the new columns before measuring or restoring the scroll position.
const afterLayout = () => new Promise<void>(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))

function prepareBook(book: LinuxDoBookContent, targetCharacters: number) {
  const index = indexEbook(book, targetCharacters)
  const toc = orderedToc(index.toc, book.title)
  const tree = withTocGroups(toc, book.toc).map(item => ({
    id: item.anchor, parentId: item.parent_anchor, title: item.title, number: item.number,
  }))
  return { book, index, toc, tree }
}

function readChapter(book: LinuxDoBookContent, anchor: string, title: string, html: string) {
  const text = new DOMParser().parseFromString(html, 'text/html').body.textContent ?? ''
  const canEdit = book.capabilities.can_edit_content
  const document: RichTextDocument = {
    id: book.id, title: book.title, content: html, format: 'html', revision: book.revision,
    capabilities: { canEdit, canEditContent: canEdit, canAnnotate: book.capabilities.can_annotate,
      editMode: book.capabilities.edit_mode, sourcePolicy: book.capabilities.source_policy },
  }
  return { anchor, title, text, document, outline: extractRichTextOutline(document) }
}

export function createEbookSession({ bookId, canPersist, title, notify }: {
  bookId: string; canPersist: () => boolean; title: (value: string) => void;
  notify: (kind: 'info' | 'error', message: string) => void
}) {
  let state = {
    data: null as ReturnType<typeof prepareBook> | null, chapter: emptyChapter, heading: '',
    loading: true, error: '', searchVersion: 0, image: '',
    draft: null as Draft | null, saving: false, sourceLoading: false,
    syncPreview: null as EbookSourceSyncReport | null, syncing: false, syncError: '',
    fontSize: readFontSize(), geometry: defaultGeometry, page: 0, pageCount: 1,
  }
  const listeners = new Set<() => void>()
  const resources = new Map<string, Promise<string>>()
  let layout: Layout = { active: false, immersive: false, columns: 1, readingMaxWidth: EBOOK_PAGE_MAX_WIDTH, paginated: false }
  let targetCharacters = 1600
  let chapterLink: string | undefined
  let viewport: HTMLDivElement | null = null
  let request: AbortController | undefined
  let generation = 0
  let moving = false
  let lastOffset = 0
  let pendingOffset: number | null = null
  let saveTimer: ReturnType<typeof setTimeout> | undefined
  let searchQuery = ''

  const allowed = () => canPersist() && Boolean(request && !request.signal.aborted)
  const paginated = () => (layout.immersive || layout.paginated) && !state.draft
  const root = () => state.draft ? null : viewport?.querySelector<HTMLElement>('.rich-text-document-reader') ?? null
  const articleIndex = () => state.data?.toc.findIndex(item => item.anchor === state.chapter.anchor) ?? -1
  const estimatedPages = () => (state.data?.index ?? emptyIndex).estimatedPages[state.chapter.anchor] ?? []
  const articleStart = () => estimatedPages()[0]?.absoluteStartOffset ?? 0

  function update(changes: Partial<typeof state>) {
    if (Object.entries(changes).every(([key, value]) => Object.is(state[key as keyof typeof state], value))) return
    state = { ...state, ...changes }
    for (const listener of listeners) listener()
  }

  function visibleOffset() {
    const document = root()
    return viewport && document ? visibleEbookCharacter(viewport, document, state.chapter.text.length,
      paginated() ? state.geometry : undefined) : 0
  }

  function position() {
    if (!paginated()) return articleStart() + visibleOffset()
    const length = estimatedPages().reduce((sum, page) => sum + page.characterCount, 0) || state.chapter.text.length
    return articleStart() + Math.round(length * state.page / Math.max(1, state.pageCount))
  }

  function persist() {
    if (!allowed() || state.loading || moving || state.draft || !state.data || !state.chapter.anchor) return
    if (layout.active && viewport?.clientHeight) lastOffset = position()
    const { book, toc } = state.data
    void updateLinuxDoBookReadingState(book.id, {
      chapter_id: state.chapter.anchor, chapter_revision: book.revision, character_offset: lastOffset,
      current_page: Math.max(1, articleIndex() + 1), page_count: Math.max(1, toc.length),
    }).catch(error => console.warn('Failed to save imported book position:', error))
  }

  function onScroll() {
    if (!layout.active || state.loading || moving || state.draft) return
    lastOffset = position()
    updateHeading()
    clearTimeout(saveTimer)
    saveTimer = setTimeout(persist, 220)
  }

  function scrollToCharacter(offset: number) {
    const document = root()
    if (viewport && document) scrollEbookToCharacter(viewport, document, Math.min(state.chapter.text.length, offset))
  }

  function elementPage(element: HTMLElement) {
    const document = root()
    return document ? ebookElementPage(document, element, state.geometry.step) : 0
  }

  function scrollToPage(behavior: ScrollBehavior = 'auto') {
    viewport?.scrollTo({ left: state.page * state.geometry.step, top: 0, behavior })
  }

  async function reflow(offset?: number) {
    const node = viewport
    if (!layout.active || !node?.clientHeight || !paginated() || !root()) return false
    const columns = layout.columns
    const measured = measureEbookPages(node, columns, layout.readingMaxWidth)
    const old = state.geometry
    const geometry = old.width === measured.width && old.height === measured.height && old.inset === measured.inset ? old : measured
    const current = generation
    update({ geometry })
    await afterLayout()
    const document = root()
    if (!document || current !== generation || !layout.active || !paginated() || node !== viewport || geometry !== state.geometry) return false
    const pageCount = ebookPageCount(document, geometry.step)
    const page = offset === undefined ? state.page
      : ebookCharacterPage(document, Math.min(state.chapter.text.length, Math.max(0, offset)), geometry.step) ?? pageCount - 1
    update({ pageCount, page: spreadStart(Math.min(page, pageCount - 1), columns) })
    scrollToPage()
    updateHeading()
    return true
  }

  function updateHeading() {
    if (!viewport) return
    let heading = state.chapter.outline[0]?.id ?? ''
    const top = viewport.getBoundingClientRect().top
    for (const item of state.chapter.outline) {
      const element = viewport.querySelector<HTMLElement>(`#${CSS.escape(item.id)}`)
      if (!element) continue
      if (paginated() ? elementPage(element) > state.page : element.getBoundingClientRect().top > top + 20) break
      heading = item.id
    }
    update({ heading })
  }

  function navigateHeading(id: string) {
    const element = viewport?.querySelector<HTMLElement>(`#${CSS.escape(id)}`)
    if (!viewport || !element) return
    if (paginated()) {
      update({ page: Math.min(elementPage(element), state.pageCount - 1), heading: id })
      scrollToPage('smooth')
    } else {
      viewport.scrollTo({ top: Math.max(0, viewport.scrollTop + element.getBoundingClientRect().top - viewport.getBoundingClientRect().top - 12),
        behavior: 'smooth' })
      update({ heading: id })
    }
    persist()
  }

  async function restore() {
    if (!layout.active || !viewport?.clientHeight) return
    if (pendingOffset === null) {
      await reflow()
      return
    }
    const pending = pendingOffset
    const start = articleStart()
    const offset = Math.max(0, pending >= start ? pending - start : pending)
    const current = generation
    if (paginated()) {
      if (!await reflow(offset)) return
    }
    else scrollToCharacter(offset)
    if (current === generation && pendingOffset === pending) pendingOffset = null
    updateHeading()
  }

  async function renderChapter(data: ReturnType<typeof prepareBook>, anchor: string, query = '') {
    const current = ++generation
    const signal = request?.signal
    const html = data.index.articleHtml[anchor] ?? ''
    const chapter = readChapter(data.book, anchor, data.toc.find(item => item.anchor === anchor)?.title ?? '', html)
    if (data.book.book_kind === 'ebook' || query) {
      const parsed = new DOMParser().parseFromString(html, 'text/html')
      if (data.book.book_kind === 'ebook') {
        await Promise.all([...parsed.querySelectorAll('[src], [href], image')].map(async node => {
          const attribute = node.hasAttribute('src') ? 'src' : node.hasAttribute('href') ? 'href' : 'xlink:href'
          const url = node.getAttribute(attribute) ?? ''
          if (!url.startsWith('/api/linux-do-books/')) return
          let resource = resources.get(url)
          if (!resource) {
            resource = fetchElectronicBookResource(url, signal).then(blobAsDataUrl)
            resources.set(url, resource)
          }
          try {
            node.setAttribute(attribute, await resource)
          } catch (error) {
            if (resources.get(url) === resource) resources.delete(url)
            if (!signal?.aborted) console.warn('Failed to load EPUB resource:', url, error)
          }
        }))
      }
      if (query) highlightEbookMatches(parsed.body, query)
      chapter.document = { ...chapter.document, content: parsed.body.innerHTML }
    }
    if (signal?.aborted || !allowed() || current !== generation) return false
    update({ data, chapter, heading: '' })
    await afterLayout()
    return current === generation && allowed()
  }

  async function load() {
    request?.abort()
    clearTimeout(saveTimer)
    const next = new AbortController()
    request = next
    generation++
    pendingOffset = null
    lastOffset = 0
    moving = true
    searchQuery = ''
    resources.clear()
    update({ loading: true, error: '', data: null, chapter: emptyChapter, heading: '',
      searchVersion: state.searchVersion + 1, image: '', draft: null, saving: false,
      sourceLoading: false, syncPreview: null, syncing: false, syncError: '', page: 0, pageCount: 1 })
    try {
      // Metadata and the reading-state endpoint independently enforce access to this book.
      const [book, progress] = await Promise.all([
        fetchLinuxDoBook(bookId, next.signal), fetchLinuxDoBookReadingState(bookId, next.signal),
      ])
      if (next.signal.aborted || !allowed()) return
      const data = prepareBook(book, targetCharacters)
      const linked = data.toc.some(item => item.anchor === chapterLink) ? chapterLink : undefined
      const anchor = linked || (data.toc.some(item => item.anchor === progress.chapter_id) ? progress.chapter_id : data.toc[0]?.anchor) || ''
      pendingOffset = linked ? null : progress.character_offset
      lastOffset = pendingOffset ?? 0
      if (!await renderChapter(data, anchor) || next.signal.aborted) return
      title(readerFileTitle(book.title, book.original_filename, book.format))
      update({ loading: false })
      await afterLayout()
      if (next.signal.aborted || !allowed()) return
      if (linked) viewport?.scrollTo({ left: 0, top: 0, behavior: 'auto' })
      await restore()
    } catch (error) {
      if (next.signal.aborted || !allowed()) return
      console.warn('Failed to load imported book:', error)
      const code = axios.isAxiosError(error) ? error.code : undefined
      update({ error: code === 'ETIMEDOUT' || code === 'ECONNABORTED' ? '电子书加载超时，请检查网络后重试'
        : code === 'ERR_NETWORK' ? '电子书连接失败，请检查网络或浏览器访问限制后重试' : '电子书读取失败' })
    } finally {
      if (!next.signal.aborted && allowed()) {
        moving = false
        update({ loading: false })
      }
    }
  }

  async function navigate(anchor: string, query = '', matchOrdinal?: number) {
    const data = state.data
    if (state.loading || !data || !allowed()) return false
    const target = data.toc.some(item => item.anchor === anchor) ? anchor : firstTocArticle(anchor, data.toc, data.book.toc)
    if (!target) return false
    if (state.draft) {
      notify('error', '请先保存或取消当前编辑')
      return false
    }
    clearTimeout(saveTimer)
    pendingOffset = null
    lastOffset = 0
    moving = true
    searchQuery = query
    viewport?.scrollTo({ left: 0, top: 0, behavior: 'auto' })
    update({ page: 0 })
    const rendering = renderChapter(data, target, query)
    const current = generation
    try {
      if (!await rendering || current !== generation) return false
      viewport?.scrollTo({ left: 0, top: 0, behavior: 'auto' })
      await reflow()
      if (current !== generation || !allowed()) return false
      if (matchOrdinal !== undefined && viewport) {
        const match = viewport.querySelector<HTMLElement>(`mark.book-search-hit[data-search-ordinal="${matchOrdinal}"]`)
        if (match) {
          if (paginated()) {
            update({ page: Math.min(elementPage(match), state.pageCount - 1) })
            scrollToPage()
          } else {
            viewport.scrollTo({ top: Math.max(0, viewport.scrollTop + match.getBoundingClientRect().top - viewport.getBoundingClientRect().top - 20),
              behavior: 'auto' })
          }
          match.focus({ preventScroll: true })
        }
      }
      updateHeading()
      moving = false
      persist()
      return true
    } finally {
      if (current === generation) moving = false
    }
  }

  async function clearSearch() {
    const { data, chapter } = state
    if (!data || !searchQuery || state.draft) return
    searchQuery = ''
    const rendering = renderChapter(data, chapter.anchor)
    const current = generation
    try {
      if (await rendering) await reflow()
    } finally {
      if (current === generation) moving = false
    }
  }

  async function turn(delta: number) {
    if (!layout.active || !paginated() || state.loading || moving) return
    const edge = delta < 0 ? state.page === 0 : state.page + layout.columns >= state.pageCount
    if (layout.immersive && edge) {
      const adjacent = state.data?.toc[articleIndex() + Math.sign(delta)]
      if (adjacent && await navigate(adjacent.anchor) && delta < 0) {
        update({ page: spreadStart(state.pageCount - 1, layout.columns) })
        scrollToPage()
        updateHeading()
        persist()
      }
      return
    }
    const last = spreadStart(state.pageCount - 1, layout.columns)
    update({ page: Math.max(0, Math.min(last, state.page + Math.sign(delta) * layout.columns)) })
    scrollToPage('smooth')
    updateHeading()
    persist()
  }

  let configured = false
  function configure(next: Layout, anchor: string | undefined, characters: number) {
    const old = layout
    const oldAnchor = chapterLink
    chapterLink = anchor
    layout = next
    if (!configured || targetCharacters !== characters) {
      configured = true
      targetCharacters = characters
      void load()
      return
    }
    if (old.active && !next.active) {
      clearTimeout(saveTimer)
      persist()
      update({ image: '', syncPreview: null })
    }
    if (anchor && anchor !== oldAnchor && anchor !== state.chapter.anchor && !state.loading) {
      void navigate(anchor)
      return
    }
    if (!next.active) return
    if (old.immersive !== next.immersive || old.columns !== next.columns) {
      pendingOffset = lastOffset
      if (!paginated()) viewport?.scrollTo({ left: 0, top: 0, behavior: 'auto' })
    } else if (old.paginated !== next.paginated) {
      update({ page: 0, pageCount: 1 })
      viewport?.scrollTo({ left: 0, top: 0, behavior: 'auto' })
    }
    if (!old.active || old.immersive !== next.immersive || old.columns !== next.columns ||
      old.paginated !== next.paginated || old.readingMaxWidth !== next.readingMaxWidth) void restore()
  }

  async function adjustFontSize(delta: number) {
    const fontSize = Math.min(MAX_READER_FONT_SIZE, Math.max(MIN_READER_FONT_SIZE, state.fontSize + delta))
    if (fontSize === state.fontSize) return
    const offset = viewport?.clientHeight ? visibleOffset() : Math.max(0, lastOffset - articleStart())
    const current = generation
    update({ fontSize })
    try { localStorage.setItem(fontKey, String(fontSize)) } catch { /* Session-only preference. */ }
    await afterLayout()
    if (current !== generation || !allowed()) return
    if (!viewport?.clientHeight) { pendingOffset = articleStart() + offset; return }
    if (paginated()) await reflow(offset)
    else scrollToCharacter(offset)
  }

  function cancelEdit() {
    if (!state.saving) update({ draft: null })
  }

  async function startEdit() {
    const book = state.data?.book
    if (!book?.capabilities.can_edit_content || !allowed() || state.draft || state.sourceLoading) return
    const signal = request?.signal
    if (book.capabilities.edit_mode === 'html') {
      const id = state.chapter.anchor
      const source = new DOMParser().parseFromString(book.content_html, 'text/html')
      const article = [...source.querySelectorAll<HTMLElement>('article[data-article-id]')].find(node => node.dataset.articleId === id)
      if (!article?.innerHTML.trim()) { notify('error', '没有找到可编辑的文章'); return }
      update({ draft: { kind: 'article', id, value: article.innerHTML.trim() } })
    } else if (book.capabilities.edit_mode === 'source') {
      update({ sourceLoading: true })
      try {
        const { content, revision, filename } = await fetchEditableEbookSource(book.id, signal)
        if (!signal?.aborted && layout.active && allowed()) update({ draft: { kind: 'source', value: content, revision, filename } })
      } catch (error) {
        if (!signal?.aborted && layout.active && allowed()) notify('error', errorMessage(error))
      } finally {
        if (!signal?.aborted) update({ sourceLoading: false })
      }
    }
  }

  async function saveEdit() {
    const { data, draft } = state
    if (!data || !draft || !allowed() || state.saving || !data.book.capabilities.can_edit_content) return
    const signal = request?.signal
    const { id, revision } = data.book
    if (data.book.capabilities.edit_mode !== (draft.kind === 'article' ? 'html' : 'source')) return
    update({ saving: true })
    try {
      const updated = draft.kind === 'article'
        ? await updateHtmlBookArticle(id, draft.id, { content_html: draft.value, revision }, signal)
        : await updateEditableEbookSource(id, { content: draft.value, revision: draft.revision }, signal)
      if (signal?.aborted || !allowed()) return
      const next = prepareBook(updated, targetCharacters)
      const anchor = draft.kind === 'article' ? draft.id : next.toc[0]?.anchor ?? ''
      update({ draft: null })
      if (await renderChapter(next, anchor)) {
        await reflow()
        if (layout.active && allowed()) notify('info', draft.kind === 'article' ? '文章已保存' : '正文已保存并重新排版')
      }
    } catch (error) {
      if (!signal?.aborted && layout.active && allowed()) notify('error', errorMessage(error))
    } finally {
      if (!signal?.aborted) update({ saving: false })
    }
  }

  function canSync() {
    const book = state.data?.book
    return Boolean(book?.capabilities.can_edit_content && book.content_html.includes('https://fde-wiki.github.io/') &&
      !state.draft && !state.syncing)
  }

  async function synchronize(apply: boolean) {
    const book = state.data?.book
    const preview = state.syncPreview
    const signal = request?.signal
    if (!book || !canSync() || !allowed() || !layout.active || (apply && !preview)) return
    update({ syncing: true, syncError: '' })
    try {
      const result = await syncEbookSource(book.id, apply ? 'apply' : 'preview', apply ? preview!.revision : book.revision, signal)
      if (signal?.aborted || !allowed()) return
      if (!apply) {
        if (layout.active) update({ syncPreview: result })
        return
      }
      update({ syncPreview: null, syncing: false })
      if (result.updated.length || result.added.length) await load()
      if (layout.active && allowed()) notify('info', `同步完成：更新 ${result.updated.length} 章，新增 ${result.added.length} 章，保留 ${result.conflicts.length} 个冲突章节`)
    } catch (error) {
      if (signal?.aborted || !allowed() || !layout.active) return
      if (apply && state.syncPreview === preview) update({ syncError: errorMessage(error) })
      else notify('error', errorMessage(error))
    } finally {
      if (!signal?.aborted) update({ syncing: false })
    }
  }

  function menuActions(): ReaderContextMenuActions {
    const { fontSize, data, draft, sourceLoading } = state
    const editMode = data?.book.capabilities.edit_mode
    return { font: { increase: fontSize < MAX_READER_FONT_SIZE, decrease: fontSize > MIN_READER_FONT_SIZE, adjust: adjustFontSize },
      edit: !draft && !sourceLoading && data?.book.capabilities.can_edit_content && (editMode === 'html' || editMode === 'source') ? startEdit : undefined,
      sync: canSync() ? () => synchronize(false) : undefined }
  }

  function followLink({ href, event }: { href: string; event: MouseEvent }) {
    event.preventDefault()
    if (href.startsWith('#')) {
      let anchor = href.slice(1)
      try { anchor = decodeURIComponent(anchor) } catch { /* Keep the literal fragment. */ }
      if (viewport?.querySelector(`#${CSS.escape(anchor)}`)) navigateHeading(anchor)
      else void navigate(anchor)
    } else if (event.target instanceof Element && event.target.closest('.imported-book-image-link')) {
      event.stopPropagation()
      update({ image: href })
    } else window.open(href, '_blank', 'noopener,noreferrer')
  }

  function keydown(event: KeyboardEvent) {
    if (!layout.active || event.defaultPrevented) return
    if (state.draft?.kind === 'article' && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault()
      void saveEdit()
      return
    }
    if (!paginated() || state.image || event.ctrlKey || event.metaKey || event.altKey ||
      (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable="true"]'))) return
    const delta = ['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : 0
    if (delta) { event.preventDefault(); void turn(delta) }
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    configure, load, turn, onScroll, keydown, persist, adjustFontSize, menuActions, followLink, allowed,
    resize: () => { if (!state.loading) void restore() },
    setViewport(element: HTMLDivElement | null) { viewport = element },
    select(id: string) { if (id.startsWith('heading:')) navigateHeading(id.slice(8)); else void navigate(id) },
    navigate, navigateHeading,
    search(hit: EbookSearchHit, query: string) { void navigate(hit.anchor, query, hit.matchOrdinal) },
    clearSearch,
    setDraft(value: string) { if (state.draft) update({ draft: { ...state.draft, value } }) },
    cancelEdit, saveEdit,
    closeImage: () => update({ image: '' }),
    closeSync: () => update({ syncPreview: null }),
    applySync: () => synchronize(true),
    dispose() {
      clearTimeout(saveTimer)
      persist()
      request?.abort()
      configured = false
      generation++
      resources.clear()
    },
  }
}
