import type { PdfOutlineEntry } from '../../../api/pdfDocuments'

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
