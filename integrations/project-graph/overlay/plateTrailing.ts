/** Editable ends and gaps around void blocks (images, equations, …).
 * TrailingBlockPlugin keeps an empty paragraph after a final non-paragraph
 * block; that placeholder is presentation only and never stored, so opening a
 * document never marks it modified. */
type Block = { type?: string; children?: unknown[]; [key: string]: unknown };

export const isEmptyParagraph = (block: Block | undefined) => !!block && block.type === 'p'
  && Array.isArray(block.children) && block.children.every(child => {
    const leaf = child as { text?: unknown; type?: unknown };
    return typeof leaf?.text === 'string' && leaf.text === '' && leaf.type === undefined;
  });

/** Drop the trailing placeholder: empty paragraphs after a non-paragraph last block. */
export function stripTrailingPlaceholder<T extends Block>(value: T[]): T[] {
  let end = value.length;
  while (end > 1 && isEmptyParagraph(value[end - 1])) end--;
  if (end === value.length || value[end - 1]?.type === 'p') return value;
  return end === value.length ? value : value.slice(0, end);
}

/** Top-level insertion index for a click at `y` between block rectangles
 * (document order). Returns null when the click is inside a block. */
export function gapIndex(rects: { top: number; bottom: number }[], y: number): number | null {
  for (let index = 0; index < rects.length; index++) {
    if (y < rects[index].top) return index;
    if (y <= rects[index].bottom) return null;
  }
  return rects.length;
}

/** Whether a gap needs a fresh paragraph: a neighbour is void, or the click is below the end. */
export function gapNeedsParagraph(before: { void: boolean; emptyParagraph: boolean } | null,
  after: { void: boolean; emptyParagraph: boolean } | null): boolean {
  if (after?.emptyParagraph || (!after && before?.emptyParagraph)) return false;
  return !!(before?.void || after?.void || !after);
}
