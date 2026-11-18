import type { PdfOutlineEntry, PdfReadingPage } from '../../../api/pdfDocuments'
import type { ReadingItem } from './ocrReadingFlow'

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

/** Index the immediate entries under the book's explicitly named pattern sections. */
export function structuredPatternGroups(entries: PdfOutlineEntry[]) {
  const groups: { chapter: PdfOutlineEntry; patterns: PdfOutlineEntry[] }[] = []
  const stack: PdfOutlineEntry[] = []
  const byChapter = new Map<string, typeof groups[number]>()
  for (const entry of entries) {
    while (stack.length && stack[stack.length - 1]!.level >= entry.level) stack.pop()
    const chapter = stack[0]
    const parent = stack[stack.length - 1]
    if (chapter && parent && parent !== chapter && entry.page != null && /^(?:\d+(?:\.\d+)*\s*)?模式$/.test(parent.title.trim())) {
      let group = byChapter.get(chapter.id)
      if (!group) {
        group = { chapter, patterns: [] }
        byChapter.set(chapter.id, group)
        groups.push(group)
      }
      group.patterns.push(entry)
    }
    stack.push(entry)
  }
  return groups
}
const normalized = (text: string) => text.replace(/[^\p{L}\p{N}]/gu, '').toLowerCase()
function headingIndex(page: PdfReadingPage, title: string) {
  const target = normalized(title).replace(/^第\d+章/, '')
  return page.blocks.findIndex(block => (block.kind !== 'marginal' || block.space_before_em > 0)
    && normalized(block.text).replace(/^第\d+章/, '') === target)
}

/** Trim evidenced heading boundaries only. OCR misses must never erase a page. */
export function structuredPages(pages: PdfReadingPage[], section: ReturnType<typeof structuredBook>[number]) {
  return pages.map(page => {
    let blocks = page.blocks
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
    return { ...page, blocks: blocks.flatMap((block, index) => {
      const title = block.text.trim()
      if (block.kind === 'marginal' && (!(block.space_before_em > 0)
        || /^[\divxlcdm\s.]+$/i.test(title) || /^\d+\s|^\d+\.\d+|第\d+章/.test(title))) return []
      // Figure captions, UI labels inside figures and the tail of a paragraph
      // often come back as OCR headings. Look for a separate line with prose after it.
      const next = blocks[index + 1]
      const leadingLanguage = !/\p{Script=Han}/u.test(section.title) || /\p{Script=Han}/u.test(title)
      const heading = leadingLanguage && title.length >= 2 && title.length <= 32 && !/^[·•●▪]|^图\s*\d|[。！!；;，,]$/.test(title)
        && block.space_before_em >= 1.65
        && (block.kind === 'heading' || Boolean(next && next.text.length >= 22 && next.kind !== 'marginal'))
      return [{ ...block, kind: heading ? 'heading' as const : 'paragraph' as const }]
    }) }
  })
}

type ReadingGroup = { kind: 'text'; item: ReadingItem }
  | { kind: 'figure'; caption: ReadingItem; fragments: ReadingItem[] }

/** Preserve OCR fragments, but keep labeled figure content out of the main text flow. */
export function groupReadingFigures(items: ReadingItem[]) {
  const groups: ReadingGroup[] = []
  for (const item of items) {
    const caption = item.block?.text.match(/^图\s*\d+\s*[-–—－.]\s*\d+\s*(.*)/)
    if (!caption || /^(?:中的|中所|所示|显示了)/.test(caption[1] ?? '')) {
      groups.push({ kind: 'text', item })
      continue
    }
    const fragments: ReadingItem[] = []
    let start = groups.length
    while (start > 0) {
      const group = groups[start - 1]!
      if (group.kind !== 'text') break
      const candidate = group.item
      const text = candidate.block?.text
      if (!text || candidate.page !== item.page || candidate.sources.length > 1 || candidate.block?.kind === 'heading'
        || text.length > (/\p{Script=Han}/u.test(text) ? 44 : 92) || /[。！？；]/.test(text)) break
      fragments.unshift(candidate)
      start--
    }
    // A short adjacent prose line is not enough evidence of OCR inside a figure.
    if (fragments.length >= 3) groups.length = start
    groups.push({ kind: 'figure', caption: item, fragments: fragments.length >= 3 ? fragments : [] })
  }
  return groups
}
