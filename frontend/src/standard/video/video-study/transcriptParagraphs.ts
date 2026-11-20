export type Segment = { start: number; end: number; text: string; fragments?: { from: number; to: number; start: number; end: number }[] }
export type Paragraph = { first: number; last: number; start: number; end: number; text: string }

const transition = /^(那(?:么|所以|我|接下来)|但(?:是)?|不过|然而|其实|所以|总之|换句话说|另一方面|接下来|首先|其次|最后|相比之下|给不了解|一是|二是)/
const dangling = /(的|和|与|把|被|对|从|在|这种|这个|所有|所谓|因为|比如说)$/

/** 阅读层的段落是原字幕的连续索引区间，绝不改写或丢弃底层逐句时间。
 * 在适合阅读的长度窗口内，优先选转折、停顿、句号作为边界；无语义线索时才按长度兜底。
 * 这属于可解释的初步分段，不把关键词规则冒充语言模型的语义理解。
 */
export function transcriptParagraphs(segments: readonly Segment[]): Paragraph[] {
  const result: Paragraph[] = []
  let first = 0
  while (first < segments.length) {
    let chars = 0, best = first + 1, bestScore = -Infinity
    for (let end = first + 1; end <= segments.length; end++) {
      const previous = segments[end - 1]!
      chars += previous.text.length
      const next = segments[end]
      const gap = next ? next.start - previous.end : 0
      const duration = previous.end - segments[first]!.start
      const complete = /[。！？!?]$/.test(previous.text.trim())
      const shift = next && transition.test(next.text.trim())
      const score = -Math.abs(chars - 170) / 6 + (shift ? 18 : 0) + (complete ? 12 : 0)
        + Math.min(Math.max(gap, 0), 3) * 9 - (dangling.test(previous.text.trim()) ? 25 : 0)
      if (chars >= 65 || !next) {
        if (score > bestScore || !next && chars < 260) { bestScore = score; best = end }
      }
      if (chars >= 300 || duration >= 65 || !next || gap >= 2.5) { if (bestScore === -Infinity) best = end; break }
    }
    const slice = segments.slice(first, best)
    result.push({ first, last: best - 1, start: slice[0]!.start, end: slice[slice.length - 1]!.end,
      text: slice.map(s => s.text).join('') })
    first = best
  }
  return result
}

/** 只在展示层补轻量连接标点，原文与编辑内容原样保存。 */
export function segmentSeparator(current: string, next?: string): string {
  if (!next) return /[。！？!?…]$/.test(current) ? '' : '。'
  if (/[，。！？；：、,.!?;:…]$/.test(current) || dangling.test(current) || /^[，。！？；：、,.!?;:]/.test(next)) return ''
  return '，'
}
