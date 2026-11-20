import type { PDFDocumentProxy, PDFPageProxy, PDFDocumentLoadingTask } from 'pdfjs-dist'

/** A book location is global; the storage backing it may be a whole PDF or a
 * collection of independently loadable PDFs. Renderers own page acquisition.
 */
export type PdfReaderDocument = Pick<PDFDocumentProxy, 'numPages' | 'getPage' | 'destroy'> & {
  releasePage?: (page: number) => void
}
export interface PdfReadingSegment { start: number; end: number; url: string; size_bytes: number; oversized_page: boolean }
type SegmentTask = Pick<PDFDocumentLoadingTask, 'promise' | 'destroy'>

/** No archive download and no eager split requests. Neighbor pages share one
 * block plan and PDF.js runtime; idle runtimes have a bounded LRU lifetime.
 */
export function createPdfSegmentDocument(
  total: number,
  blockPages: number,
  locate: (page: number) => Promise<PdfReadingSegment[]>,
  open: (segment: PdfReadingSegment) => SegmentTask,
  maxIdle = 2,
): PdfReaderDocument {
  const plans = new Map<number, Promise<PdfReadingSegment[]>>()
  const leases = new Map<number, number>()
  const runtimes = new Map<number, { segment: PdfReadingSegment; task: SegmentTask; used: number }>()
  let destroyed = false, clock = 0
  const active = (part: PdfReadingSegment) => [...leases].some(([page, count]) => count > 0 && page >= part.start && page <= part.end)
  const prune = () => {
    const idle = [...runtimes.values()].filter(item => !active(item.segment)).sort((a, b) => b.used - a.used)
    for (const item of idle.slice(maxIdle)) {
      runtimes.delete(item.segment.start)
      void item.task.destroy().catch(() => undefined)
    }
    // Planning is cheap metadata, but must also stay bounded for thousand-page books.
    while (plans.size > 64) plans.delete(plans.keys().next().value!)
  }
  return {
    numPages: total,
    async getPage(page: number): Promise<PDFPageProxy> {
      if (destroyed || page < 1 || page > total) throw new Error('PDF page is unavailable')
      leases.set(page, (leases.get(page) || 0) + 1)
      const block = Math.floor((page - 1) / blockPages)
      let plan = plans.get(block)
      if (!plan) {
        plan = locate(page).catch(error => { plans.delete(block); throw error })
        plans.set(block, plan)
      }
      const segments = await plan
      if (destroyed || !leases.get(page)) throw new DOMException('Aborted', 'AbortError')
      const segment = segments.find(item => item.start <= page && item.end >= page)
      if (!segment) throw new Error('PDF segment does not cover the requested page')
      let runtime = runtimes.get(segment.start)
      if (!runtime) {
        runtime = { segment, task: open(segment), used: ++clock }
        runtimes.set(segment.start, runtime)
      }
      runtime.used = ++clock
      try {
        const pdf = await runtime.task.promise
        const result = await pdf.getPage(page - segment.start + 1)
        if (destroyed || !leases.get(page)) throw new DOMException('Aborted', 'AbortError')
        return result
      } catch (error) {
        if (runtimes.get(segment.start) === runtime) runtimes.delete(segment.start)
        void runtime.task.destroy().catch(() => undefined)
        throw error
      } finally { prune() }
    },
    releasePage(page: number) {
      const count = leases.get(page) || 0
      if (count <= 1) leases.delete(page)
      else leases.set(page, count - 1)
      prune()
    },
    async destroy() {
      destroyed = true
      leases.clear(); plans.clear()
      const tasks = [...runtimes.values()].map(item => item.task.destroy().catch(() => undefined))
      runtimes.clear()
      await Promise.all(tasks)
    },
  }
}
