import { useLayoutEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { searchPdfDocument, type PdfSearchHit, type PdfSearchPage } from '@/api/pdfDocuments'

export interface SearchScope { title: string; start: number; end: number }
export interface SearchTarget { page: number; occurrence: number; query: string; block?: number }

interface PageResults extends PdfSearchPage {
  loaded: number
  matches: PdfSearchHit[]
  open: boolean
  busy: boolean
  error: string
  limit: number
}

interface SearchResults {
  pages: PageResults[]
  total: number
  busy: boolean
  error: string
}

const INITIAL: SearchResults = { pages: [], total: 0, busy: false, error: '' }
const MATCHES_PER_EXPANSION = 5

function appendHits(page: PageResults, hits: PdfSearchHit[]): PageResults {
  const matches = [...page.matches]
  for (const hit of hits) {
    const previous = matches[matches.length - 1]
    if (previous && hit.block !== undefined && previous.block === hit.block
      && hit.start !== undefined && hit.end !== undefined && previous.end !== undefined
      && hit.start <= previous.end) {
      matches[matches.length - 1] = {
        ...previous,
        snippet: previous.snippet + hit.snippet.slice(previous.end - hit.start),
        end: Math.max(previous.end, hit.end),
      }
    } else if (!(previous && hit.block === undefined && previous.snippet === hit.snippet)) {
      // Older OCR responses omit offsets and repeat the entire context for each occurrence.
      matches.push(hit)
    }
  }
  return { ...page, matches, loaded: page.loaded + hits.length }
}

function createSearch(pdfId: number, query: string, start: number, end: number | undefined,
  publish: (state: SearchResults) => void, delay: number) {
  const controller = new AbortController()
  const { signal } = controller
  const pages = new Map<number, PageResults>()
  let state = { ...INITIAL, busy: true }
  const update = (patch: Partial<SearchResults> = {}) => {
    state = { ...state, ...patch, pages: [...pages.values()] }
    publish(state)
  }
  const updatePage = (page: PageResults, patch: Partial<PageResults>) => {
    const next = { ...page, ...patch }
    pages.set(page.page, next)
    update()
    return next
  }

  async function loadPage(number: number) {
    let page = pages.get(number)
    if (!page?.open || page.busy || signal.aborted) return
    page = updatePage(page, { busy: true, error: '' })
    try {
      // Keep the raw offset even when several adjacent hits share one display snippet.
      while (page.open && page.loaded < page.count && page.matches.length <= page.limit) {
        const data = await searchPdfDocument(pdfId, { q: query, start: number, end: number, offset: page.loaded }, signal)
        if (signal.aborted) return
        const hits = data.hits.filter(hit => hit.page === number)
        if (!hits.length) break
        const latest = pages.get(number)!
        page = updatePage(latest, appendHits(latest, hits))
      }
    } catch {
      if (!signal.aborted) updatePage(pages.get(number)!, { error: '加载失败，点击重试' })
    } finally {
      if (!signal.aborted) updatePage(pages.get(number)!, { busy: false })
    }
  }

  async function search() {
    try {
      const data = await searchPdfDocument(pdfId, { q: query, start, end }, signal)
      if (signal.aborted) return
      const summaries = data.pages ?? []
      const open = data.total <= 20 && summaries.length <= 3
      const hitsByPage = new Map<number, PdfSearchHit[]>()
      for (const hit of data.hits) {
        const group = hitsByPage.get(hit.page)
        if (group) group.push(hit)
        else hitsByPage.set(hit.page, [hit])
      }
      for (const summary of summaries) {
        const page: PageResults = { ...summary, loaded: 0, matches: [], open, busy: false,
          error: '', limit: MATCHES_PER_EXPANSION }
        pages.set(summary.page, appendHits(page, hitsByPage.get(summary.page) ?? []))
      }
      update({ total: data.total })
      if (open) {
        for (const page of pages.keys()) {
          if (signal.aborted) return
          await loadPage(page)
        }
      }
    } catch (error) {
      if (signal.aborted) return
      const detail: unknown = isAxiosError(error) ? error.response?.data?.detail : undefined
      update({ error: typeof detail === 'string' && detail ? detail : '搜索暂不可用，请重试' })
    } finally {
      if (!signal.aborted) update({ busy: false })
    }
  }

  update()
  const timer = window.setTimeout(() => { void search() }, delay)
  return {
    toggle(number: number) {
      const page = pages.get(number)
      if (!page || signal.aborted) return
      if (updatePage(page, { open: !page.open }).open) void loadPage(number)
    },
    expand(number: number) {
      const page = pages.get(number)
      if (!page?.open || page.busy || signal.aborted) return
      updatePage(page, { limit: page.limit + MATCHES_PER_EXPANSION })
      void loadPage(number)
    },
    loadPage,
    dispose() {
      window.clearTimeout(timer)
      controller.abort()
    },
  }
}

export function usePdfBookSearch(pdfId: number, query: string, scope: SearchScope | null, enabled: boolean) {
  const [results, setResults] = useState(INITIAL)
  const [retry, setRetry] = useState(0)
  const lastRetry = useRef(0)
  const current = useRef<ReturnType<typeof createSearch> | null>(null)
  const start = scope?.start ?? 1
  const end = scope?.end

  useLayoutEffect(() => {
    const delay = retry === lastRetry.current ? 300 : 0
    lastRetry.current = retry
    if (!enabled || !query.trim()) {
      setResults(INITIAL)
      return
    }
    const search = createSearch(pdfId, query, start, end, setResults, delay)
    current.current = search
    return () => {
      search.dispose()
      current.current = null
    }
  }, [pdfId, query, start, end, enabled, retry])

  return {
    results,
    retry: () => setRetry(previous => previous + 1),
    togglePage: (page: number) => current.current?.toggle(page),
    expandPage: (page: number) => current.current?.expand(page),
    retryPage: (page: number) => { void current.current?.loadPage(page) },
  }
}
