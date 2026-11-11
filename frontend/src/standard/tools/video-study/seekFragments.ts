import type { Segment } from './transcriptParagraphs'
import type { SearchChunk } from './transcriptSearch'

/** Split only the clickable layer; text, paragraph layout and edit indices stay intact. */
export function seekFragments(part: Segment, original: Segment, chunks: SearchChunk[]) {
  const ranges = part.text === original.text && original.fragments?.length
    ? original.fragments : [{ from: 0, to: part.text.length, start: part.start, end: part.end }]
  return ranges.map(range => {
    let offset = 0
    const pieces = chunks.flatMap(chunk => {
      const begin = offset; offset += chunk.text.length
      const from = Math.max(range.from, begin), to = Math.min(range.to, offset)
      return from < to ? [{ text: chunk.text.slice(from - begin, to - begin), match: chunk.match }] : []
    })
    return { ...range, chunks: pieces }
  })
}
