type Entry = { id: string; page: number | null; level: number }

/** A PDF outline is an index of jump targets. It cannot restrict the book's
 * scrolling extent. A page-less group resolves only within its descendants.
 */
export function pdfOutlineTarget(entries: Entry[], id: string, total: number): number | null {
  const index = entries.findIndex(entry => entry.id === id)
  if (index < 0 || total < 1) return null
  const node = entries[index]!
  for (let i = index; i < entries.length; i++) {
    const entry = entries[i]!
    if (i > index && entry.level <= node.level) break
    if (entry.page !== null && entry.page >= 1 && entry.page <= total) return entry.page
  }
  return null
}
