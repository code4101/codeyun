import test from 'node:test'
import assert from 'node:assert/strict'
import type { PDFDocumentProxy, PDFPageProxy } from 'pdfjs-dist'
import { createPdfSegmentDocument, type PdfReadingSegment } from './pdfSegmentDocument.ts'

function segment(page: number): PdfReadingSegment[] {
  const start = Math.floor((page - 1) / 8) * 8 + 1
  return [{ start, end: start + 7, url: `/segment/${start}`, size_bytes: 4000, oversized_page: false }]
}
function opener(opened: number[], closed: number[]) {
  return (part: PdfReadingSegment) => {
    opened.push(part.start)
    return {
      promise: Promise.resolve({ getPage: async (local: number) => ({ pageNumber: local }) as PDFPageProxy } as PDFDocumentProxy),
      destroy: async () => { closed.push(part.start) },
    }
  }
}

test('opening the book fetches nothing; neighboring global pages share one segment', async () => {
  const opened: number[] = [], closed: number[] = [], located: number[] = []
  const doc = createPdfSegmentDocument(542, 8, async page => { located.push(page); return segment(page) }, opener(opened, closed))
  assert.deepEqual(opened, [])
  assert.deepEqual(located, [])
  const [a, b] = await Promise.all([doc.getPage(30), doc.getPage(31)])
  assert.equal(a.pageNumber, 6)
  assert.equal(b.pageNumber, 7)
  assert.equal(doc.numPages, 542)
  assert.equal(located.length, 1)
  assert.deepEqual(opened, [25])
  doc.releasePage!(30); doc.releasePage!(31)
  await doc.destroy()
  assert.deepEqual(closed, [25])
})

test('scrolling across segment boundaries keeps global navigation and evicts idle runtimes', async () => {
  const opened: number[] = [], closed: number[] = []
  const doc = createPdfSegmentDocument(542, 8, async page => segment(page), opener(opened, closed), 0)
  assert.equal((await doc.getPage(32)).pageNumber, 8)
  assert.equal((await doc.getPage(33)).pageNumber, 1)
  doc.releasePage!(32)
  assert.deepEqual(closed, [25])
  assert.equal((await doc.getPage(34)).pageNumber, 2)
  assert.deepEqual(opened, [25, 33])
  doc.releasePage!(33); doc.releasePage!(34)
  await doc.destroy()
  assert.deepEqual(closed, [25, 33])
})

test('leaving a page before its block is located does not start a PDF transfer', async () => {
  const opened: number[] = [], closed: number[] = []
  let locate!: (parts: PdfReadingSegment[]) => void
  const doc = createPdfSegmentDocument(542, 8, () => new Promise(resolve => { locate = resolve }), opener(opened, closed))
  const request = doc.getPage(30)
  const rejected = assert.rejects(request, { name: 'AbortError' })
  doc.releasePage!(30)
  locate(segment(30))
  await rejected
  assert.deepEqual(opened, [])
  await doc.destroy()
})
