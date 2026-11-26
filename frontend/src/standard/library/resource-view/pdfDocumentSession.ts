import { getDocument, GlobalWorkerOptions, type PDFDocumentLoadingTask } from 'pdfjs-dist'
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.mjs?url'
import { fetchPdfContentUrl, fetchPdfDocument, fetchPdfReadingManifest, fetchPdfReadingSegments,
  type PdfDocumentDetail } from '@/api/pdfDocuments'
import { createPdfContentRecovery } from './pdfContentRecovery'
import { createPdfSegmentDocument, type PdfReaderDocument } from './pdfSegmentDocument'
import { deletePdfBinary, readPdfBinary, writePdfBinary } from './pdfBinaryCache'
import { cacheDownloadedPdf } from './pdfDownloadCache'

// The version query invalidates browsers' previously cached worker MIME response.
GlobalWorkerOptions.workerSrc = `${pdfWorkerUrl}?module-mime=1`
const pdfOptions = { disableStream: true, disableAutoFetch: true, rangeChunkSize: 256 * 1024,
  useSystemFonts: true, wasmUrl: '/pdfjs/wasm/' }

interface Snapshot {
  detail: PdfDocumentDetail | null
  document: PdfReaderDocument | null
  loading: boolean
  contentLoading: boolean
  error: string
  contentError: string
}

const empty: Readonly<Snapshot> = { detail: null, document: null, loading: false, contentLoading: false, error: '', contentError: '' }

/** One authorized resource owns its requests, rendering worker, renewal and binary cache. */
export function createPdfDocumentSession({ owner, active, visible, onContentFailure }: {
  owner: () => number | undefined
  active: () => boolean
  visible: () => boolean
  onContentFailure: () => void
}) {
  const listeners = new Set<() => void>()
  const recovery = createPdfContentRecovery()
  let snapshot = empty
  let scope = new AbortController()
  let task: PDFDocumentLoadingTask | null = null
  let reload: Promise<void> | null = null
  let renewal: ReturnType<typeof setTimeout> | undefined

  function update(changes: Partial<Snapshot>) {
    snapshot = { ...snapshot, ...changes }
    for (const listener of [...listeners]) listener()
  }

  function releaseRuntime() {
    const previous = task ?? snapshot.document
    task = null
    if (snapshot.document) update({ document: null })
    // Worker destruction may wait on an interrupted range. A fresh runtime can open immediately.
    if (previous) void previous.destroy().catch(() => undefined)
  }

  function reset() {
    scope.abort()
    scope = new AbortController()
    clearTimeout(renewal)
    recovery.reset()
    reload = null
    releaseRuntime()
  }

  async function load(id: number | null) {
    reset()
    const { signal } = scope
    update({ ...empty, loading: id !== null, error: id === null ? 'PDF 地址无效' : '' })
    if (id === null) return null
    try {
      const detail = await fetchPdfDocument(id, signal)
      if (signal.aborted) return null
      if (!detail || detail.access.capabilities.can_read === false) {
        update({ loading: false, error: 'PDF 不存在或不可访问' })
        return null
      }
      update({ detail, loading: false })
      return detail
    } catch (error) {
      if (!signal.aborted) {
        console.warn('Failed to load PDF document:', error)
        update({ loading: false, error: '没有权限访问该 PDF' })
      }
      return null
    }
  }

  async function openOriginal(detail: PdfDocumentDetail, url: string, signal: AbortSignal) {
    releaseRuntime()
    const accountId = owner()
    const key = accountId && detail.content_hash ? `${accountId}:${detail.id}:${detail.content_hash}` : ''
    const cached = key ? await readPdfBinary(key) : null
    signal.throwIfAborted()
    try {
      task = getDocument({ ...(cached ? { data: cached } : { url }), ...pdfOptions })
      const document = await task.promise
      signal.throwIfAborted()
      update({ document, contentLoading: false })
      if (!cached && key && (detail.size_bytes ?? Infinity) <= 100 * 1024 * 1024) {
        void cacheDownloadedPdf(document, () => !signal.aborted && snapshot.document === document && owner() === accountId,
          data => writePdfBinary(key, data)).catch(() => undefined)
      }
    } catch (error) {
      if (!signal.aborted) {
        releaseRuntime()
        if (cached) await deletePdfBinary(key)
      }
      throw error
    }
  }

  async function openContent(detail: PdfDocumentDetail, signal: AbortSignal) {
    clearTimeout(renewal)
    update({ contentLoading: true, contentError: '' })
    const { id } = detail
    let message = ''
    for (let attempt = 0; attempt < 3 && !signal.aborted; attempt++) {
      try {
        const manifest = await fetchPdfReadingManifest(id, signal)
        signal.throwIfAborted()
        if (manifest.mode === 'segments') {
          releaseRuntime()
          recovery.reset()
          const document = createPdfSegmentDocument(manifest.page_count, manifest.block_pages,
            page => fetchPdfReadingSegments(id, page, signal),
            segment => getDocument({ url: segment.url, ...pdfOptions,
              httpHeaders: { Authorization: `Bearer ${localStorage.getItem('token') || ''}` } }))
          update({ document, contentLoading: false })
        } else {
          const { url, expires_in } = await fetchPdfContentUrl(id, signal)
          signal.throwIfAborted()
          recovery.renewed(expires_in)
          await openOriginal(detail, url, signal)
          signal.throwIfAborted()
          renewal = setTimeout(refreshIfDue, recovery.delay())
        }
        return
      } catch (error) {
        if (signal.aborted) return
        console.warn('Failed to load PDF content:', error)
        message = (error instanceof Error ? error.message : '').slice(0, 160)
        if (attempt < 2) await new Promise(resolve => setTimeout(resolve, 400 * (attempt + 1)))
      }
    }
    if (signal.aborted) return
    update({ contentLoading: false, contentError: message ? `PDF 内容加载失败：${message}` : 'PDF 内容加载失败，请刷新后重试' })
    onContentFailure()
  }

  function reloadContent() {
    if (reload) return reload
    const { detail } = snapshot
    if (!detail || scope.signal.aborted) return Promise.resolve()
    const request = openContent(detail, scope.signal).finally(() => { if (reload === request) reload = null })
    reload = request
    return request
  }

  function refreshIfDue() {
    if (active() && visible() && recovery.due()) void reloadContent()
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    load, reloadContent, refreshIfDue, contentDue: recovery.due,
    recover(error: unknown) {
      if (reload || !snapshot.detail || !active() || !recovery.recover(error)) return false
      void reloadContent()
      return true
    },
    dispose() { listeners.clear(); reset(); scope.abort(); snapshot = empty },
  }
}
