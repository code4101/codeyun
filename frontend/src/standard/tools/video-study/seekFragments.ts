import type { Segment } from './transcriptParagraphs'
import type { SearchChunk } from './transcriptSearch'

/** Split the interactive and playback-highlight layer; text, paragraph layout and edit indices stay intact. */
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

/** Return a stable character offset, so playback ticks only repaint on fragment boundaries. */
export function activeSeekFragment(segment: Segment | undefined, time: number): number {
  if (!segment || time < segment.start || time >= segment.end) return -1
  if (!segment.fragments?.length) return 0
  // Forced alignment can overlap neighboring boundaries by a few milliseconds.
  // Prefer the later fragment, matching the timeline's latest-start rule.
  for (let i = segment.fragments.length - 1; i >= 0; i--) {
    const fragment = segment.fragments[i]!
    if (fragment.start <= time && time < fragment.end) return fragment.from
  }
  return -1
}
