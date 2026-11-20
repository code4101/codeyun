import { fetchPdfPagePreview } from '@/api/pdfDocuments'
import { createPdfResourceCache } from '@/api/pdfResourceCache'

// Cache blobs rather than object URLs: every mounted page owns and revokes its URL.
const readPreview = createPdfResourceCache<Blob>(32)
export function getPagePreview(pdfId: number, page: number, revision: string, signal: AbortSignal) {
  const key = `${localStorage.getItem('token') || ''}:${pdfId}:${revision}:${page}`
  return readPreview(key, () => fetchPdfPagePreview(pdfId, page, undefined, revision), signal)
}
