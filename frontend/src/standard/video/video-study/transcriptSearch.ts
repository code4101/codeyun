export type SearchChunk = { text: string; match: boolean }

/** Match the original paragraph, then map ranges back to timed sentences.
 * Literal text stays escaped by Vue; even a match spanning two captions keeps both seek targets.
 */
export function transcriptSearch(texts: readonly string[], query: string): SearchChunk[][] {
  const term = query.trim()
  const ranges = term ? [...texts.join('').matchAll(new RegExp(term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'giu'))]
    .map(m => ({ start: m.index!, end: m.index! + m[0].length })) : []
  let offset = 0
  return texts.map(text => {
    const start = offset
    offset += text.length
    const chunks: SearchChunk[] = []
    let cursor = 0
    for (const range of ranges) {
      const from = Math.max(0, range.start - start), to = Math.min(text.length, range.end - start)
      if (from >= to) continue
      if (cursor < from) chunks.push({ text: text.slice(cursor, from), match: false })
      chunks.push({ text: text.slice(from, to), match: true })
      cursor = to
    }
    if (cursor < text.length) chunks.push({ text: text.slice(cursor), match: false })
    return chunks
  })
}
