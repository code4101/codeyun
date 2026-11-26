import { useCallback, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { renewPdfReaderLease, updatePdfUserState, type PdfOutlineEntry } from '@/api/pdfDocuments'
import { spreadStart, turnSpread } from '../library/readerSpread'
import type { ReaderContextMenuActions } from '../library/readerMenuRequest'
import { createPdfDocumentSession } from './pdfDocumentSession'
import { createPdfOutlineSession } from './pdfOutlineSession'
import { pdfChapterOutline } from './pdfChapterOutline'
import { pdfOutlineTarget } from './pdfOutlineTarget'
import { PDF_ZOOM_STEPS, type PdfReadingView, type PdfToolbarActions, type PdfToolbarState } from './PdfReaderToolbar'
import type { PdfSectionReaderHandle } from './pdfSectionReaderController'
import type { PageFindRequest } from './PdfPageFind'
import type { SearchScope, SearchTarget } from './usePdfBookSearch'

export interface PdfReaderEnvironment {
  documentId: number
  owner?: number
  active: boolean
  immersive: boolean
  columns: number
  address: { documentId: number; structured: boolean; entry?: string }
  replaceAddress: (changes: { reading?: string; entry?: string }) => void
  title: (value: string) => void
  canPersist: () => boolean
  leftOpen: () => boolean
  openTool: (id: string) => void
  closeCompactTool: (id: string) => void
  setTurn: (callback: ((direction: number) => void) | null) => void
  setStatus: (text: string) => void
  notify: (kind: 'info' | 'error', message: string) => void
}

function readPreference(key: string) {
  try { return localStorage.getItem(key) } catch { return null }
}

function writePreference(key: string, value: string) {
  try { localStorage.setItem(key, value) } catch { /* Session-only preference. */ }
}

function notesItems(entries: PdfOutlineEntry[]) {
  const parents: PdfOutlineEntry[] = []
  return entries.map(entry => {
    while (parents.length && parents[parents.length - 1].level >= entry.level) parents.pop()
    const item = { id: entry.id, title: entry.title, parentId: parents[parents.length - 1]?.id }
    parents.push(entry)
    return item
  })
}

interface Location { page: number; zoom: string }
const maxZoom = PDF_ZOOM_STEPS[PDF_ZOOM_STEPS.length - 1]

export function usePdfReader(environment: PdfReaderEnvironment) {
  const { documentId, owner, active, immersive, columns, address } = environment
  const env = useRef(environment)
  env.current = environment
  const viewKey = `codeyun.pdf.reading-view.${documentId}`
  const cropKey = `codeyun.pdf.crop.${documentId}`
  const outlineKey = `codeyun.reader.outline-level.pdf:${documentId}`
  const [readingView, setReadingView] = useState<PdfReadingView>(() => {
    if (address.documentId === documentId && address.structured) return 'structured'
    const saved = readPreference(viewKey)
    return saved === 'structured' || saved === 'ocr' ? saved : 'pdf'
  })
  const view = useRef(readingView)
  const [cropEnabled, setCrop] = useState(() => readPreference(cropKey) === 'true')
  const [outlineLevel, setLevel] = useState(() => {
    const saved = Number(readPreference(outlineKey))
    return [1, 2, 3, 4].includes(saved) ? saved : 0
  })
  const [location, setLocation] = useState<Location>({ page: 1, zoom: 'page-width' })
  const [locationReady, setLocationReady] = useState(false)
  const current = useRef(location)
  function changeLocation(changes: Partial<Location>) {
    const next = { ...current.current, ...changes }
    if (next.page === current.current.page && next.zoom === current.current.zoom) return
    current.current = next
    setLocation(next)
  }
  const { page, zoom } = location
  const [renderedPage, setRenderedPage] = useState(0)
  const [renderedZoom, setRenderedZoom] = useState(100)
  const [rendering, setRendering] = useState(false)
  const [renderError, setRenderError] = useState('')
  const [textReload, setTextReload] = useState(0)
  const [ocrContextPage, setOcrContextPage] = useState(1)
  const [ocrActiveId, setOcrActiveId] = useState('')
  const [surface, setSurface] = useState<{ root: HTMLElement } | null>(null)
  const [findRequest, setFindRequest] = useState<PageFindRequest | null>(null)
  const [searchScope, setSearchScope] = useState<SearchScope | null>(null)
  const [sharing, setSharing] = useState(false)
  const [scrollRequest, setScrollRequest] = useState<{ page: number } | null>(null)
  const [textRequest, setTextRequest] = useState<{ page: number; title?: string; after?: () => void } | null>(null)
  const textReader = useRef<PdfSectionReaderHandle | null>(null)
  const setTextReader = useCallback((reader: PdfSectionReaderHandle) => { textReader.current = reader }, [])
  const setTextRoot = useCallback((root: HTMLElement | null) => {
    setSurface(old => old?.root === root || (!old && !root) ? old : root ? { root } : null)
  }, [])
  const searchNavigation = useRef(0)
  const saveTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const wheelZoom = useRef<'in' | 'out' | null>(null)
  const [session] = useState(() => createPdfDocumentSession({
    owner: () => env.current.owner, active: () => env.current.active,
    visible: () => document.visibilityState !== 'hidden',
    onContentFailure: () => env.current.notify('error', 'PDF 内容加载失败'),
  }))
  const [outlineSession] = useState(createPdfOutlineSession)
  const [outlineReady, setOutlineReady] = useState(false)
  const { detail, document: source, loading: loadingDocument, contentLoading, error, contentError } = useSyncExternalStore(session.subscribe, session.getSnapshot)
  const { entries } = useSyncExternalStore(outlineSession.subscribe, outlineSession.getSnapshot)
  const pageCount = source?.numPages || detail?.metadata.page_count || 0
  const loading = loadingDocument || Boolean(detail && !locationReady)
  const previewAvailable = Boolean(locationReady && owner && detail?.metadata.status === 'ready' && pageCount)
  const canNavigate = Boolean(source || previewAvailable)
  const canManage = Boolean(detail?.access.capabilities.can_manage_access)
  const pageMax = Math.max(pageCount || page || 1, 1)
  const chapterOutline = useMemo(() => pdfChapterOutline(entries, readingView === 'ocr' ? ocrContextPage : page, outlineLevel),
    [entries, readingView, ocrContextPage, page, outlineLevel])
  const outlineIds = useMemo(() => chapterOutline.items.map(item => item.id), [chapterOutline])
  const notesTree = useMemo(() => notesItems(entries), [entries])
  const notesPage = readingView === 'ocr' ? ocrContextPage : page
  const preceding = entries.filter(entry => entry.page != null && entry.page <= notesPage)
  const notesChapterId = preceding[preceding.length - 1]?.id || ''
  const sectionLink = readingView === 'structured' && address.documentId === documentId && address.entry
  const waitingForSectionLink = Boolean(sectionLink && !outlineReady)
  const legacyPage = sectionLink && outlineReady && pageCount
    ? pdfOutlineTarget(entries, sectionLink, pageCount) : null
  const pdfError = contentError || renderError
  const clampPage = (value: number) => Math.min(Math.max(1, Math.floor(value || 1)), Math.max(pageCount || value || 1, 1))

  function persist() {
    const { detail: allowed, document: pdf } = session.getSnapshot()
    if (!env.current.canPersist() || !allowed?.access.capabilities.can_update_state) return
    const { page, zoom } = current.current
    const stateJson = { ...allowed.my_state?.state_json }
    delete stateJson.section_id
    const max = pdf?.numPages || allowed.metadata.page_count || page
    return updatePdfUserState(allowed.id, {
      current_page: Math.min(Math.max(1, Math.floor(page || 1)), max), zoom,
      sidebar_open: env.current.leftOpen(), state_json: stateJson,
    }).then(state => {
      if (session.getSnapshot().detail === allowed) allowed.my_state = state
    }).catch(error => console.warn('Failed to save PDF reader state:', error))
  }

  function scheduleSave() {
    if (!session.getSnapshot().detail?.access.capabilities.can_update_state) return
    clearTimeout(saveTimer.current)
    saveTimer.current = setTimeout(() => { saveTimer.current = undefined; void persist() }, 300)
  }

  function changeView(next: PdfReadingView, syncAddress = true) {
    if (view.current === next) return
    view.current = next
    setReadingView(next)
    setSurface(null)
    setFindRequest(null)
    setTextRequest(null)
    if (next === 'ocr') {
      setOcrContextPage(current.current.page)
      setOcrActiveId('')
    }
    writePreference(viewKey, next)
    const { address, replaceAddress } = env.current
    if (syncAddress && address.documentId === documentId) {
      replaceAddress({ reading: next === 'structured' ? 'structured' : undefined, entry: next === 'structured' ? address.entry : undefined })
    }
    const { detail, document } = session.getSnapshot()
    if (next === 'pdf' && detail && !document) void session.reloadContent()
  }

  function clearLegacyEntry(next: number) {
    if (legacyPage !== null && legacyPage !== next) env.current.replaceAddress({ reading: 'structured', entry: undefined })
  }

  function goToPage(target: number, title?: string, after?: () => void) {
    const next = clampPage(target)
    if (view.current === 'structured') {
      changeLocation({ page: next })
      setRenderedPage(next)
      setTextRequest({ page: next, title, after })
      clearLegacyEntry(next)
      scheduleSave()
    } else if (view.current === 'ocr') {
      changeLocation({ page: next })
      setOcrContextPage(next)
      setTextRequest({ page: next, after })
    } else if (canNavigate) {
      changeLocation({ page: next })
      if (source && session.contentDue()) void session.reloadContent()
      else {
        if (!immersive) setScrollRequest({ page: next })
        scheduleSave()
      }
      after?.()
    } else after?.()
  }

  function handleTextLocation(id: string, next: number) {
    if (view.current === 'structured') {
      if (next === current.current.page) return
      setRenderedPage(next)
      clearLegacyEntry(next)
    } else if (view.current === 'ocr') setOcrActiveId(id)
    else return
    changeLocation({ page: next })
    scheduleSave()
  }

  function onContinuousPage(next: number) {
    if (view.current !== 'pdf' || next === current.current.page) return
    changeLocation({ page: next })
    setRenderedPage(next)
    scheduleSave()
  }

  function navigateOutline(id: string) {
    if (view.current === 'structured') env.current.closeCompactTool('toc')
    const next = pdfOutlineTarget(entries, id, pageCount)
    if (next !== null) goToPage(next, entries.find(entry => entry.id === id)?.title)
  }

  function navigateChapterOutline(id: string) {
    if (view.current === 'ocr') { void textReader.current?.scrollToSection(id); return }
    if (view.current === 'structured') env.current.closeCompactTool('outline')
    const entry = entries.find(item => item.id === id)
    if (entry?.page) goToPage(entry.page, entry.title)
  }

  function openSectionSearch(id: string) {
    const index = entries.findIndex(entry => entry.id === id)
    if (index < 0) return
    const entry = entries[index]
    let boundary = index + 1
    while (boundary < entries.length && entries[boundary].level > entry.level) boundary++
    const start = entry.page || entries.slice(index + 1, boundary).find(item => item.page)?.page
    if (!start) { env.current.notify('info', '该目录没有页码，暂不能确定搜索范围'); return }
    const next = entries.slice(boundary).find(item => item.page != null && item.page >= start)?.page
    setSearchScope({ title: entry.title, start, end: next ? Math.max(start, next - 1) : pageMax })
    env.current.openTool('search')
  }

  function navigateSearch(hit: SearchTarget) {
    const request = ++searchNavigation.current
    const structured = view.current === 'structured'
    if (structured) env.current.closeCompactTool('search')
    else changeView('pdf')
    goToPage(hit.page, undefined, () => {
      if (searchNavigation.current !== request || view.current !== (structured ? 'structured' : 'pdf')) return
      setFindRequest({ query: hit.query, occurrence: hit.occurrence, page: structured ? hit.page : undefined })
    })
  }

  const spread = spreadStart(page - 1, columns)
  const canGoPrevious = canNavigate && spread > 0 && !rendering
  const canGoNext = canNavigate && spread + columns < pageCount && !rendering
  const canGoRandom = canNavigate && pageCount > 1 && !rendering
  const canZoomOut = Boolean(source && renderedZoom > PDF_ZOOM_STEPS[0] && !rendering)
  const canZoomIn = Boolean(source && renderedZoom < maxZoom && !rendering)
  function turn(direction: number) {
    if (direction < 0 ? canGoPrevious : canGoNext) goToPage(turnSpread(current.current.page, pageCount, direction, columns))
  }

  function setZoom(next: string) {
    if (!session.getSnapshot().document) return
    changeLocation({ zoom: next })
    scheduleSave()
  }

  function directionalZoom(direction: 'in' | 'out', wasRendering = rendering) {
    if (!source || wasRendering) return
    const currentZoom = /^\d+$/.test(current.current.zoom) ? Number(current.current.zoom) : renderedZoom
    const next = direction === 'in'
      ? PDF_ZOOM_STEPS.find(step => step > currentZoom + 0.1) ?? maxZoom
      : [...PDF_ZOOM_STEPS].reverse().find(step => step < currentZoom - 0.1) ?? PDF_ZOOM_STEPS[0]
    if (direction === 'in' ? renderedZoom < maxZoom : renderedZoom > PDF_ZOOM_STEPS[0]) setZoom(String(next))
  }

  const toolbar: PdfToolbarState = {
    view: readingView, page, pageCount, pageMax, zoom, canNavigate, canGoPrevious, canGoNext, canGoRandom,
    canZoom: Boolean(source), canZoomOut, canZoomIn, canRefresh: Boolean(detail), refreshing: contentLoading, canShare: canManage,
  }
  const actions: PdfToolbarActions = {
    setView: changeView, goToPage, previous: () => turn(-1), next: () => turn(1), setZoom,
    random: () => {
      if (!canGoRandom) return
      const next = Math.floor(Math.random() * pageCount) + 1
      goToPage(next === page ? next % pageCount + 1 : next)
    },
    zoomOut: () => directionalZoom('out'), zoomIn: () => directionalZoom('in'),
    refresh: () => { if (view.current === 'pdf') void session.reloadContent(); else setTextReload(value => value + 1) },
    share: () => { if (canManage) setSharing(true) },
  }

  useLayoutEffect(() => {
    let disposed = false
    void session.load(Number.isInteger(documentId) && documentId > 0 ? documentId : null).then(allowed => {
      if (disposed || !allowed || session.getSnapshot().detail !== allowed) return
      const saved = allowed.my_state
      env.current.title(allowed.display_title || allowed.title)
      changeLocation({ page: Math.max(1, Math.floor(saved?.current_page || 1)),
        zoom: saved?.zoom && saved.zoom !== 'auto' ? saved.zoom : 'page-width' })
      setLocationReady(true)
      const directory = outlineSession.open(allowed.id, allowed.access.role)
      if (view.current === 'pdf') void session.reloadContent()
      void directory.then(() => {
        if (disposed || session.getSnapshot().detail !== allowed) return
        const { address } = env.current
        if (view.current === 'structured' && address.documentId === allowed.id && address.entry) {
          const total = session.getSnapshot().document?.numPages || allowed.metadata.page_count || 0
          const target = pdfOutlineTarget(outlineSession.getSnapshot().entries, address.entry, total)
          if (target !== null) changeLocation({ page: target })
        }
        setOutlineReady(true)
      })
    })
    const lease = setInterval(() => {
      const id = session.getSnapshot().detail?.id
      if (id) void renewPdfReaderLease(id).catch(() => undefined)
    }, 120000)
    document.addEventListener('visibilitychange', session.refreshIfDue)
    window.addEventListener('online', session.refreshIfDue)
    return () => {
      disposed = true
      searchNavigation.current++
      void persist()
      clearTimeout(saveTimer.current)
      clearInterval(lease)
      document.removeEventListener('visibilitychange', session.refreshIfDue)
      window.removeEventListener('online', session.refreshIfDue)
      outlineSession.dispose()
      session.dispose()
    }
  }, [documentId, session, outlineSession])

  const previousSource = useRef(source)
  useLayoutEffect(() => {
    if (previousSource.current === source) return
    previousSource.current = source
    if (!source) setSurface(null)
    setRenderedPage(0)
    if (!source || !immersive || columns !== 1 || view.current !== 'pdf') setRendering(false)
    wheelZoom.current = null
    setRenderError('')
    if (source) changeLocation({ page: clampPage(current.current.page) })
  }, [source])
  useLayoutEffect(() => {
    if (!immersive || columns !== 1 || readingView !== 'pdf') {
      setRendering(false)
      wheelZoom.current = null
    }
  }, [immersive, columns, readingView])
  useLayoutEffect(() => { if (active) session.refreshIfDue(); else void persist() }, [active])
  useLayoutEffect(() => {
    if (address.structured && address.documentId === documentId) changeView('structured', false)
  }, [address.structured, address.documentId, documentId])
  useLayoutEffect(() => {
    if (legacyPage !== null) goToPage(legacyPage, entries.find(entry => entry.id === address.entry)?.title)
  }, [legacyPage, address.entry])
  useLayoutEffect(() => {
    if (!textRequest || readingView === 'pdf' || !textReader.current) return
    let cancelled = false
    void textReader.current.scrollToPage(textRequest.page, textRequest.title).then(() => {
      if (!cancelled) textRequest.after?.()
    })
    return () => { cancelled = true }
  }, [textRequest, readingView])

  const handlers = useRef({ turn, canGoPrevious, canGoNext })
  handlers.current = { turn, canGoPrevious, canGoNext }
  useLayoutEffect(() => {
    if (active) env.current.setTurn(readingView === 'structured' ? null : direction => handlers.current.turn(direction))
  }, [active, readingView])
  useLayoutEffect(() => {
    if (!active) return
    const first = spread + 1
    const last = Math.min(pageCount, first + columns - 1)
    env.current.setStatus(pageCount ? `${first === last ? first : `${first}–${last}`} / ${pageCount}` : pdfError ? '加载失败' : '正在加载…')
  }, [active, spread, pageCount, columns, pdfError])
  useLayoutEffect(() => {
    if (!active) return
    function keydown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey ||
        (event.target instanceof HTMLElement && event.target.closest('input, textarea, select, dialog[open], [contenteditable="true"], [role="textbox"]'))) return
      if (view.current === 'structured') {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        event.preventDefault()
        textReader.current?.scrollByLine(event.key === 'ArrowDown' ? 1 : -1)
      } else if ((event.key === 'ArrowLeft' || event.key === 'ArrowUp') && handlers.current.canGoPrevious) {
        event.preventDefault()
        handlers.current.turn(-1)
      } else if ((event.key === 'ArrowRight' || event.key === 'ArrowDown') && handlers.current.canGoNext) {
        event.preventDefault()
        handlers.current.turn(1)
      }
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  }, [active])

  const menuActions = useRef<ReaderContextMenuActions>({})
  menuActions.current = readingView === 'pdf' ? { crop: { enabled: cropEnabled, toggle() {
    const next = !cropEnabled
    setCrop(next)
    writePreference(cropKey, String(next))
  } } } : {}
  const readMenu = useRef(() => menuActions.current).current

  return {
    detail, source, loading, contentLoading, error, pdfError, previewAvailable, canManage,
    page, zoom, pageCount, renderedPage, readingView, cropEnabled, sharing, outlineSession, entries, outlineLevel,
    chapterOutline, outlineIds, notesTree, notesChapterId, ocrActiveId, textReload, surface, findRequest, searchScope,
    scrollRequest, toolbar, actions, readMenu, waitingForSectionLink, reload: session.reloadContent, recover: session.recover,
    goToPage, navigateOutline, navigateChapterOutline, openSectionSearch, navigateSearch, onContinuousPage, handleTextLocation,
    clearScope: () => setSearchScope(null), closeShare: () => setSharing(false),
    navigateSearchEntry(id: string) { env.current.closeCompactTool('search'); navigateOutline(id) },
    setOutlineLevel(level: number) { setLevel(level); writePreference(outlineKey, String(level)) },
    setTextReader, setTextRoot, setRenderedZoom,
    showOriginal(target: number) { changeLocation({ page: clampPage(target) }); changeView('pdf'); if (canNavigate) goToPage(target) },
    onRendering(busy: boolean) {
      setRendering(busy)
      if (!busy && wheelZoom.current) {
        const direction = wheelZoom.current
        wheelZoom.current = null
        if (immersive && columns === 1 && view.current === 'pdf') directionalZoom(direction, false)
      }
    },
    onRendered(next: number) { setRenderedPage(next); setRenderError('') },
    onSingleError(reason: unknown) { if (!session.recover(reason)) setRenderError('PDF 页面渲染失败') },
    onWheel(event: WheelEvent) {
      if (view.current !== 'pdf' || !event.ctrlKey || !source) return
      event.preventDefault()
      const direction = event.deltaY < 0 ? 'in' : 'out'
      if (rendering) wheelZoom.current = direction
      else directionalZoom(direction)
    },
  }
}
