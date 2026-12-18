/** Card rows can be hidden as a whole (`openai`) or by column (`openai:api`). */
export function isQuotaRowVisible(
  hidden: readonly string[],
  rowId: string,
  blocks: readonly string[],
) {
  return !hidden.includes(rowId)
    && (blocks.length === 0 || blocks.some(block => !hidden.includes(block)))
}

export function isQuotaBlockVisible(
  hidden: readonly string[],
  rowId: string,
  blockId: string,
) {
  return !hidden.includes(rowId) && !hidden.includes(blockId)
}

/**
 * Toggle one card row or column preference.
 *
 * Showing a row restores all of its columns. Showing one column while its row
 * was hidden keeps the sibling columns hidden instead of revealing the row.
 */
export function toggleQuotaVisibility(
  hidden: readonly string[],
  rowId: string,
  id: string,
  visible: boolean,
  blocks: readonly string[],
): string[] {
  if (!visible) return hidden.includes(id) ? [...hidden] : [...hidden, id]
  if (rowId === id) {
    return hidden.filter(item => item !== id && !item.startsWith(`${id}:`))
  }
  const next = hidden.filter(item => item !== id && item !== rowId)
  if (hidden.includes(rowId)) {
    for (const block of blocks) {
      if (block !== id && !next.includes(block)) next.push(block)
    }
  }
  return next
}
