import type { PdfOutlineEntry, PdfReadingPage } from '../../../api/pdfDocuments'
import type { ReadingItem } from './ocrReadingFlow'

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
/** Format OCR blocks within a physical page. Section bookmarks never cut the text. */
export function structuredPageBlocks(page: PdfReadingPage): PdfReadingPage['blocks'] {
  return page.blocks.flatMap((block, index) => {
    const title = block.text.trim()
    if (block.kind === 'marginal' && block.space_before_em <= 0) return []
    const next = page.blocks[index + 1]
    const heading = title.length >= 2 && title.length <= 32 && !/^[·•●▪]|^图\s*\d|[。！!；;，,]$/.test(title)
      && block.space_before_em >= 1.65
      && (block.kind === 'heading' || block.font_scale >= 1.45
        || Boolean(next && next.text.length >= 22 && next.kind !== 'marginal'))
    return [{ ...block, kind: heading ? 'heading' as const : 'paragraph' as const }]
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
