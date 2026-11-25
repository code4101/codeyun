import type { NoteCalendarSummaryResponse, NoteProgramRequest, NoteProgramResponse } from '@/api/noteRepository'
import { createCalendarDataCache } from './calendarDataCache'
import type { CalendarQueryPlan, CalendarSummaryRequest } from './calendarQueryPlan'

type Bucket = Omit<NoteCalendarSummaryResponse['buckets'][number], 'key'>
type CacheEntry<Request, Response> = { request: Request; response: Response; cachedAt: number }
interface LoadOptions {
  silent?: boolean
  skipCache?: boolean
  background?: boolean
}

interface QueryOptions {
  owner: string
  signal?: AbortSignal
  getPlan: () => CalendarQueryPlan
  isActive: () => boolean
  onInactive: () => void
  fetchSummary: (request: CalendarSummaryRequest, signal: AbortSignal) => Promise<NoteCalendarSummaryResponse>
  queryTab: (request: NoteProgramRequest, signal: AbortSignal) => Promise<NoteProgramResponse | undefined>
  applyTab: (request: NoteProgramRequest, response: NoteProgramResponse) => void
  notice: (kind: 'success' | 'error', text: string) => void
  perf?: (label: string, startedAt: number) => void
}

const staleAfter = 120_000
const emptyBuckets: Readonly<Record<string, Bucket>> = {}
const emptyPages: Readonly<Record<string, number>> = {}
const emptyPending: ReadonlySet<string> = new Set<string>()

/** Owns calendar read lifetimes and bounded caches. Consumers only subscribe to snapshots. */
export function createCalendarQueryController(options: QueryOptions) {
  const lifecycle = new AbortController()
  const signal = options.signal ? AbortSignal.any([options.signal, lifecycle.signal]) : lifecycle.signal
  const scanCache = (owner: string) => createCalendarDataCache<CacheEntry<NoteProgramRequest, NoteProgramResponse>>(`notes.calendar.data.v6:${owner}`)
  const summaryCache = (owner: string) => createCalendarDataCache<CacheEntry<CalendarSummaryRequest, NoteCalendarSummaryResponse>>(`notes.calendar.summary.v7:${owner}`)
  let scans = scanCache(options.owner)
  let summaries = summaryCache(options.owner)
  let activeKey = ''
  let summaryKey = ''
  let version = 0
  let read: AbortController | undefined
  let pageReads = new AbortController()
  const listeners = new Set<() => void>()
  const backgroundKeys = new Map<string, number>()
  let snapshot = { loading: false, buckets: emptyBuckets, fallbackPages: emptyPages, loadingMore: emptyPending }

  function publish(patch: Partial<typeof snapshot>) {
    snapshot = { ...snapshot, ...patch }
    for (const listener of listeners) listener()
  }

  function changePlan(key: string) {
    if (key === activeKey) return
    activeKey = key
    read?.abort()
    read = undefined
    pageReads.abort()
    pageReads = new AbortController()
    ++version
    publish({ loading: false, loadingMore: emptyPending })
  }

  function clearSummary() {
    summaryKey = ''
    publish({ buckets: emptyBuckets })
  }

  function applySummary(key: string, response: NoteCalendarSummaryResponse) {
    summaryKey = key
    const buckets = Object.fromEntries(response.buckets.map(bucket => [
      bucket.key, { total_nodes: Number(bucket.total_nodes || 0), nodes: bucket.nodes || [] },
    ]))
    publish({ buckets })
  }

  function rememberSummary(key: string, request: CalendarSummaryRequest, response: NoteCalendarSummaryResponse) {
    summaries.set(key, { request, response, cachedAt: Date.now() })
  }

  function revalidate(key: string) {
    if (!options.isActive()) {
      options.onInactive()
      return
    }
    if (backgroundKeys.has(key)) return
    const revision = version
    backgroundKeys.set(key, revision)
    queueMicrotask(async () => {
      try {
        if (!signal.aborted && version === revision && options.getPlan().key === key) {
          await refresh({ silent: true, skipCache: true, background: true })
        }
      } finally {
        if (backgroundKeys.get(key) === revision) backgroundKeys.delete(key)
      }
    })
  }

  async function refresh({ silent, skipCache, background }: LoadOptions = {}) {
    if (signal.aborted) return
    const { key, request, summary } = options.getPlan()
    changePlan(key)
    if (background && read) return
    read?.abort()
    read = undefined
    const started = options.perf ? performance.now() : 0
    const cachedSummary = summary && !skipCache ? summaries.get(key) : undefined
    const cachedScan = !summary && !skipCache ? scans.get(key) : undefined
    if (cachedSummary || cachedScan) {
      if (cachedSummary) {
        applySummary(key, cachedSummary.response)
        const expanded = cachedSummary.response.buckets.some(bucket => expandedBucket(cachedSummary.request, bucket.key, bucket.nodes.length))
        if (!expanded && Date.now() - cachedSummary.cachedAt > staleAfter) revalidate(key)
      } else if (cachedScan) {
        options.applyTab(cachedScan.request, cachedScan.response)
        clearSummary()
        if (Date.now() - cachedScan.cachedAt > staleAfter) revalidate(key)
      }
      publish({ loading: false })
      options.perf?.('refreshData(cache-hit)', started)
      return
    }
    const current = new AbortController()
    const requestSignal = AbortSignal.any([signal, current.signal])
    read = current
    if (!background) publish({ loading: true })
    try {
      if (summary) {
        const response = await options.fetchSummary(summary, requestSignal)
        if (requestSignal.aborted || options.getPlan().key !== key) return
        if (background && summaryKey === key && summary.buckets.some(bucket => (
          snapshot.loadingMore.has(bucket.key) || expandedBucket(summary, bucket.key, snapshot.buckets[bucket.key]?.nodes.length ?? 0)
        ))) return
        rememberSummary(key, summary, response)
        applySummary(key, response)
      } else {
        const response = await options.queryTab(request, requestSignal)
        if (!response || requestSignal.aborted || options.getPlan().key !== key) return
        scans.set(key, { request, response, cachedAt: Date.now() })
        clearSummary()
      }
      if (!silent) options.notice('success', '已刷新')
    } catch (error) {
      if (requestSignal.aborted) return
      if (!background) options.notice('error', '日历加载失败，请稍后重试')
      console.warn('Calendar query failed', error)
    } finally {
      if (read === current) {
        read = undefined
        if (!signal.aborted) publish({ loading: false })
      }
      options.perf?.('refreshData(query-program)', started)
    }
  }

  async function loadMore(bucketKey: string) {
    if (signal.aborted || snapshot.loadingMore.has(bucketKey)) return
    const { key, summary } = options.getPlan()
    if (!summary) {
      publish({ fallbackPages: { ...snapshot.fallbackPages, [bucketKey]: (snapshot.fallbackPages[bucketKey] ?? 1) + 1 } })
      return
    }
    const bucket = summary.buckets.find(item => item.key === bucketKey)
    const existing = snapshot.buckets[bucketKey]
    if (!bucket || !existing || key !== summaryKey || existing.nodes.length >= existing.total_nodes) return
    const target = Math.min(existing.total_nodes, (Math.floor(existing.nodes.length / bucket.limit) + 1) * bucket.limit)
    const requestSignal = AbortSignal.any([signal, pageReads.signal])
    publish({ loadingMore: new Set([...snapshot.loadingMore, bucketKey]) })
    try {
      const { buckets: [extra] } = await options.fetchSummary({ ...summary, buckets: [{ ...bucket,
        limit: target - existing.nodes.length, exclude_ids: existing.nodes.map(note => note.id),
      }] }, requestSignal)
      if (!extra || requestSignal.aborted || key !== summaryKey || snapshot.buckets[bucketKey] !== existing) return
      const nodes = new Map(existing.nodes.map(note => [String(note.id), note]))
      for (const note of extra.nodes) nodes.set(String(note.id), note)
      const updated = { ...snapshot.buckets, [bucketKey]: { total_nodes: extra.total_nodes, nodes: [...nodes.values()] } }
      const buckets = Object.entries(updated).map(([key, bucket]) => ({ key, ...bucket }))
      rememberSummary(key, summary, { buckets, nodes: [], total_nodes: buckets.reduce((sum, item) => sum + item.total_nodes, 0) })
      publish({ buckets: updated })
    } catch (error) {
      if (requestSignal.aborted) return
      console.error('加载更多日历节点失败', error)
      options.notice('error', '加载失败，请重试')
    } finally {
      if (!requestSignal.aborted) {
        const loadingMore = new Set(snapshot.loadingMore)
        loadingMore.delete(bucketKey)
        publish({ loadingMore })
      }
    }
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    changePlan, refresh, loadMore,
    invalidate() {
      changePlan('')
      scans.clear()
      summaries.clear()
      backgroundKeys.clear()
    },
    changeOwner(owner: string) {
      changePlan('')
      scans = scanCache(owner)
      summaries = summaryCache(owner)
      backgroundKeys.clear()
      publish({ fallbackPages: emptyPages })
      clearSummary()
    },
    dispose() {
      lifecycle.abort()
      listeners.clear()
    },
  }
}

function expandedBucket(request: CalendarSummaryRequest, key: string, count: number) {
  const bucket = request.buckets.find(item => item.key === key)
  return bucket !== undefined && count > bucket.limit
}
