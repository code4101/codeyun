import type { PdfOutlineEntry, PdfReadingPage } from '../../../api/pdfDocuments'

/** The printed outline is the authority; internal prose headings remain optional. */
export function structuredBook(entries: PdfOutlineEntry[], total: number) {
  const parents: PdfOutlineEntry[] = []
  return entries.flatMap((entry, index) => {
    while (parents.length && parents[parents.length - 1]!.level >= entry.level) parents.pop()
    const path = [...parents, entry]
    parents.push(entry)
    if (!entry.page) return []
    const next = entries.slice(index + 1).find(item => item.page !== null && item.page >= entry.page!)
    let boundary = index + 1
    while (boundary < entries.length && entries[boundary]!.level > entry.level) boundary++
    const after = entries.slice(boundary).find(item => item.page !== null && item.page >= entry.page!)
    return [{ ...entry, page: entry.page, path, chapter: path.find(item => item.level === 0),
      end: next?.page ?? total, nextTitle: next?.title,
      extent: after?.page ? Math.max(entry.page, after.page - 1) : total,
      parentId: path[path.length - 2]?.id }]
  })
}
const normalized = (text: string) => text.replace(/[^\p{L}\p{N}]/gu, '').toLowerCase()
function headingIndex(page: PdfReadingPage, title: string) {
  const target = normalized(title).replace(/^第\d+章/, '')
  return page.blocks.findIndex(block => block.kind !== 'marginal' && normalized(block.text).replace(/^第\d+章/, '') === target)
}

/** Trim evidenced heading boundaries only. OCR misses must never erase a page. */
export function structuredPages(pages: PdfReadingPage[], section: ReturnType<typeof structuredBook>[number]) {
  return pages.map(page => {
    const sizes = page.blocks.filter(b => b.kind === 'paragraph' && b.text.length > 45).map(b => b.font_size_estimate_pt).filter(Boolean).sort((a, b) => a - b)
    const bodySize = sizes[Math.floor(sizes.length / 2)] || 0
    // OCR's top/bottom band can contain real subsection headings. Recover them
    // from spacing/type evidence, without assuming a fixed vocabulary/template.
    let blocks = page.blocks.flatMap(block => {
      if (block.kind === 'marginal') {
        if (!(block.space_before_em > 0) || /^[\divxlcdm\s.]+$/i.test(block.text) || /^\d+\s|^\d+\.\d+|第\d+章/.test(block.text)) return []
        return [{ ...block, kind: block.text.length <= 30 ? 'heading' as const : 'paragraph' as const }]
      }
      if (block.kind === 'paragraph' && block.text.length < 30 && block.space_before_em >= .8 && bodySize && block.font_size_estimate_pt > bodySize * 1.04) return [{ ...block, kind: 'heading' as const }]
      return [block]
    })
    if (page.page === section.page) {
      const start = headingIndex({ ...page, blocks }, section.title)
      if (start >= 0) blocks = blocks.slice(start + 1)
    }
    if (page.page === section.end && section.nextTitle) {
      const end = headingIndex({ ...page, blocks }, section.nextTitle)
      // A different section starts on this boundary page. If OCR cannot locate
      // it, retain the page with its source link rather than fabricate a cut.
      if (end >= 0) blocks = blocks.slice(0, end)
    }
    return { ...page, blocks }
  })
}
