import { getPdfPageOcr, getPdfReadingPages, type PdfOutlineEntry, type PdfReadingPage } from '@/api/pdfDocuments'
import { ocrOutlineSections } from './ocrOutlineSections'
import { titleKey } from './ocrSectionBoundary'

export interface PdfSectionReaderInput {
  pdfId: number
  page: number
  total: number
  entries: PdfOutlineEntry[]
  outlineIds: string[]
  scopeId: string
  active: boolean
  revision: string
  continuous?: boolean
  onLocation: (id: string, page: number) => void
  onTextReady: (root: HTMLElement | null) => void
}

export interface PdfSectionReaderHandle {
  scrollToSection(id: string): Promise<void>
  scrollToPage(page: number, title?: string): Promise<void>
  scrollByLine(direction: number): void
}

export type OcrSection = ReturnType<typeof ocrOutlineSections>[number]
const BATCH_SIZE = 8
const PREFETCH_MARGIN = 400

function startingState(page: number, serial = 0) {
  return { serial, pages: [] as PdfReadingPage[], firstPage: page, nextPage: page,
    loading: false, loadingEarlier: false, recognizing: null as number | null, error: '', earlierError: false }
}
type State = ReturnType<typeof startingState>

export function createPdfSectionReader() {
  let state = startingState(1)
  const listeners = new Set<() => void>()
  let input: PdfSectionReaderInput | undefined
  let sections: OcrSection[] = []
  let endPage = 0
  let rangeKey = ''
  let generation = new AbortController()
  let pending: Promise<void> | undefined
  let navigation = 0
  let navigating = false
  let scroll: HTMLElement | null = null
  let article: HTMLElement | null = null
  let sentinel: HTMLElement | null = null
  let observer: IntersectionObserver | undefined
  let locationFrame = 0
  let prefetchFrame = 0
  let rendered = 0
  const layoutWaiters = new Set<{ serial: number; resolve: () => void }>()

  function update(patch: Partial<State>) {
    state = { ...state, ...patch, serial: state.serial + 1 }
    listeners.forEach(listener => listener())
    return state.serial
  }

  function afterLayout(serial = state.serial) {
    if (serial <= rendered) return Promise.resolve()
    return new Promise<void>(resolve => layoutWaiters.add({ serial, resolve }))
  }

  function notifyTextReady() {
    if (input?.continuous) input.onTextReady(article)
  }

  function invalidate() {
    generation.abort()
    generation = new AbortController()
    pending = undefined
    cancelAnimationFrame(locationFrame)
    cancelAnimationFrame(prefetchFrame)
    navigation++
    navigating = false
    for (const waiter of layoutWaiters) waiter.resolve()
    layoutWaiters.clear()
  }

  function reset(page: number) {
    invalidate()
    update(startingState(page))
    if (input?.continuous) input.onTextReady(null)
    scroll?.scrollTo(0, 0)
  }

  function nearestBlock(root: HTMLElement | null, top: number) {
    return Array.from(root?.querySelectorAll<HTMLElement>('[data-source-pages]') ?? [])
      .find(block => block.getBoundingClientRect().bottom > top)
  }

  function blocksOnPage(page: number) {
    return Array.from(article?.querySelectorAll<HTMLElement>('[data-source-pages]') ?? [])
      .filter(block => block.dataset.sourcePages?.split(',').includes(String(page)))
  }

  function syncLocation() {
    cancelAnimationFrame(locationFrame)
    locationFrame = requestAnimationFrame(() => {
      if (!input?.active || navigating || !scroll) return
      const top = scroll.getBoundingClientRect().top + 80
      const section = Array.from(scroll.querySelectorAll<HTMLElement>('[data-outline-id]'))
        .find(element => element.getBoundingClientRect().bottom > top)
      if (!section?.dataset.outlineId) return
      const block = nearestBlock(section, top)
      const page = Number(block?.dataset.sourcePages?.split(',')[0] ?? section.dataset.startPage)
      input.onLocation(section.dataset.outlineId, page)
    })
  }

  function loadMore(): Promise<void> {
    if (pending) return pending
    if (!input?.active || state.nextPage > endPage) return Promise.resolve()
    const request = loadBatch(input.pdfId, generation.signal)
    pending = request
    void request.finally(() => { if (pending === request) pending = undefined })
    return request
  }

  function nearEnd() {
    if (!scroll || !sentinel) return false
    const view = scroll.getBoundingClientRect()
    return view.height > 0 && sentinel.getBoundingClientRect().top < view.bottom + PREFETCH_MARGIN
  }

  async function loadBatch(pdfId: number, signal: AbortSignal) {
    const start = state.nextPage
    const end = Math.min(start + BATCH_SIZE - 1, endPage)
    update({ loading: true, error: '' })
    try {
      const batch = await getPdfReadingPages(pdfId, start, end, signal)
      if (signal.aborted) return
      await afterLayout(update({ pages: [...state.pages, ...batch], nextPage: end + 1 }))
      if (signal.aborted) return
      syncLocation()
      notifyTextReady()
      // The same sentinel can remain onscreen after short or empty batches.
      if (input?.continuous) prefetchFrame = requestAnimationFrame(() => {
        if (!signal.aborted && !state.error && nearEnd()) void loadMore()
      })
    } catch {
      if (!signal.aborted) update({ error: '读取失败' })
    } finally {
      if (!signal.aborted) update({ loading: false })
    }
  }

  async function loadEarlier() {
    if (!input?.active || !input.continuous || state.firstPage <= 1 || state.loadingEarlier) return
    const signal = generation.signal
    const end = state.firstPage - 1
    const start = Math.max(1, end - BATCH_SIZE + 1)
    update({ loadingEarlier: true, earlierError: false })
    try {
      const batch = await getPdfReadingPages(input.pdfId, start, end, signal)
      if (signal.aborted || !scroll) return
      const view = scroll
      const anchor = nearestBlock(article, view.getBoundingClientRect().top)
      const anchorTop = anchor?.getBoundingClientRect().top
      const sourcePage = Number(anchor?.dataset.sourcePages?.split(',')[0])
      await afterLayout(update({ firstPage: start, pages: [...batch, ...state.pages] }))
      if (signal.aborted) return
      const replacement = anchor?.isConnected ? anchor : blocksOnPage(sourcePage)[0]
      if (replacement && anchorTop !== undefined) view.scrollTop += replacement.getBoundingClientRect().top - anchorTop
      notifyTextReady()
    } catch {
      if (!signal.aborted) update({ earlierError: true })
    } finally {
      if (!signal.aborted) update({ loadingEarlier: false })
    }
  }

  async function recognize(page: number) {
    if (!input?.active || state.recognizing !== null) return
    const { pdfId, revision } = input
    const signal = generation.signal
    update({ recognizing: page })
    try {
      await getPdfPageOcr(pdfId, page, signal, revision)
      if (signal.aborted) return
      const [result] = await getPdfReadingPages(pdfId, page, page, signal)
      if (signal.aborted || !result) return
      await afterLayout(update({ pages: state.pages.map(previous => previous.page === page ? result : previous) }))
      if (!signal.aborted) notifyTextReady()
    } catch {
      if (!signal.aborted) update({ error: '识别失败，请稍后重试' })
    } finally {
      if (!signal.aborted) update({ recognizing: null })
    }
  }

  function reveal(element: HTMLElement | undefined) {
    if (element && scroll) scroll.scrollTop += element.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 12
  }

  async function navigate(id: string, page: number, title?: string) {
    if (!input?.active) return
    if (input.continuous && (page < state.firstPage || page >= state.nextPage)
      && (page !== state.firstPage || state.error)) reset(page)
    const signal = generation.signal
    const version = ++navigation
    navigating = true
    try {
      while (state.nextPage <= page && state.nextPage <= endPage && !state.error
        && !signal.aborted && version === navigation) await loadMore()
      await afterLayout()
      if (!input?.active || signal.aborted || version !== navigation || !scroll || state.error) return
      if (input.continuous) {
        const blocks = blocksOnPage(page)
        reveal((title ? blocks.find(block => titleKey(block.textContent ?? '') === titleKey(title)) : undefined) ?? blocks[0])
      } else {
        reveal(Array.from(scroll.querySelectorAll<HTMLElement>('[data-outline-id]')).find(section => section.dataset.outlineId === id))
      }
      input.onLocation(id, page)
    } finally {
      if (version === navigation) navigating = false
    }
  }

  async function scrollToPage(page: number, title?: string) {
    if (!input?.active || !input.total) return
    if (input.continuous) return navigate('body', Math.min(input.total, Math.max(1, page)), title)
    const target = sections.find(section => section.id === input?.scopeId && section.start === page)
      ?? [...sections].reverse().find(section => section.start <= page) ?? sections[0]
    if (target) return navigate(target.id, target.start)
  }

  async function scrollToSection(id: string) {
    if (input?.continuous) {
      const entry = input.entries.find(item => item.id === id)
      if (entry?.page) return scrollToPage(entry.page, entry.title)
    } else {
      const target = sections.find(section => section.id === id)
      if (target) return navigate(target.id, target.start)
    }
  }

  function requestEarlier() {
    if (scroll && scroll.scrollTop < 8 && !state.earlierError && !state.loading) void loadEarlier()
  }

  function observe() {
    observer?.disconnect()
    observer = undefined
    if (!input?.active || !sentinel || !scroll) return
    observer = new IntersectionObserver(entries => {
      if (!state.error && entries.some(entry => entry.isIntersecting) && nearEnd()) void loadMore()
    }, { root: scroll, rootMargin: `${PREFETCH_MARGIN}px` })
    observer.observe(sentinel)
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    snapshot: () => state,
    configure(next: PdfSectionReaderInput, nextSections: OcrSection[]) {
      const previous = input
      input = next
      sections = nextSections
      endPage = next.continuous ? next.total : Math.max(...sections.map(section => section.end))
      const nextRange = next.continuous ? String(next.total) : JSON.stringify(sections)
      const changed = !previous || previous.pdfId !== next.pdfId || previous.revision !== next.revision
        || previous.continuous !== next.continuous || rangeKey !== nextRange
      rangeKey = nextRange
      if (changed) {
        const start = next.continuous ? Math.max(1, Math.min(next.page, next.total)) : Math.min(...sections.map(section => section.start))
        reset(start)
        if (next.active) void scrollToPage(next.page)
      } else if (previous.active && !next.active) {
        invalidate()
        update({ loading: false, loadingEarlier: false, recognizing: null })
      } else if (!previous.active && next.active && state.nextPage === state.firstPage) {
        void scrollToPage(next.page)
      }
      if (previous?.active !== next.active) observe()
    },
    rendered(snapshot: State, view: HTMLElement | null, body: HTMLElement | null, marker: HTMLElement | null) {
      const moved = view !== scroll || marker !== sentinel
      scroll = view
      article = body
      sentinel = marker
      rendered = snapshot.serial
      for (const waiter of layoutWaiters) {
        if (waiter.serial > rendered) continue
        layoutWaiters.delete(waiter)
        waiter.resolve()
      }
      if (moved) observe()
    },
    dispose() {
      input = undefined
      invalidate()
      observer?.disconnect()
      observer = undefined
      scroll = article = sentinel = null
    },
    scrollToPage, scrollToSection, syncLocation, loadMore, loadEarlier, recognize, requestEarlier,
    scrollByLine(direction: number) {
      if (!input?.active) return
      if (direction < 0) requestEarlier()
      scroll?.scrollBy({ top: direction * 56 })
    },
  }
}
