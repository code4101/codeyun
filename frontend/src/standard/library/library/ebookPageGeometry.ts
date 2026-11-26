export const EBOOK_PAGE_MAX_WIDTH = 820
export const EBOOK_PAGE_GAP = 40
const PAGE_SIDE_PADDING = 24

export interface EbookPageGeometry {
  width: number
  height: number
  inset: number
  step: number
}

export function measureEbookPages(viewport: HTMLElement, columns: number, maxWidth: number): EbookPageGeometry {
  const gapWidth = (columns - 1) * EBOOK_PAGE_GAP
  const width = Math.max(280, Math.min(maxWidth, (viewport.clientWidth - PAGE_SIDE_PADDING * 2 - gapWidth) / columns))
  return {
    width,
    height: Math.max(240, viewport.clientHeight - 56),
    inset: Math.max(PAGE_SIDE_PADDING, (viewport.clientWidth - width * columns - gapWidth) / 2),
    step: width + EBOOK_PAGE_GAP,
  }
}

export function ebookPageCount(root: HTMLElement, step: number) {
  return Math.max(1, Math.ceil((root.scrollWidth + EBOOK_PAGE_GAP - 1) / step))
}

function pageAt(root: HTMLElement, left: number, step: number) {
  return Math.max(0, Math.floor((left - root.getBoundingClientRect().left + 1) / Math.max(1, step)))
}

export function ebookElementPage(root: HTMLElement, element: HTMLElement, step: number) {
  return pageAt(root, element.getClientRects()[0]?.left ?? element.getBoundingClientRect().left, step)
}

function textPosition(root: HTMLElement, characterOffset: number) {
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  let offset = characterOffset
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (offset <= node.length) return { node, offset }
    offset -= node.length
  }
  return null
}

export function ebookCharacterPage(root: HTMLElement, characterOffset: number, step: number) {
  const position = textPosition(root, characterOffset)
  if (!position) return null
  const { node, offset } = position
  const range = root.ownerDocument.createRange()
  const start = Math.max(0, Math.min(node.length - 1, offset))
  range.setStart(node, start)
  range.setEnd(node, Math.min(node.length, start + 1))
  const bounds = range.getClientRects()[0] ?? range.getBoundingClientRect()
  return pageAt(root, bounds.left, step)
}

export function scrollEbookToCharacter(viewport: HTMLElement, root: HTMLElement, characterOffset: number) {
  const position = textPosition(root, characterOffset)
  if (!position) {
    viewport.scrollTo({ top: viewport.scrollHeight, behavior: 'auto' })
    return
  }
  const range = root.ownerDocument.createRange()
  range.setStart(position.node, position.offset)
  range.collapse(true)
  const top = viewport.scrollTop + range.getBoundingClientRect().top - viewport.getBoundingClientRect().top - 8
  viewport.scrollTo({ top: Math.max(0, top), behavior: 'auto' })
}

export function visibleEbookCharacter(
  viewport: HTMLElement, root: HTMLElement, characterCount: number, page?: EbookPageGeometry,
) {
  const bounds = viewport.getBoundingClientRect()
  const rootBounds = root.getBoundingClientRect()
  const ownerDocument = root.ownerDocument as Document & {
    caretRangeFromPoint?: (x: number, y: number) => Range | null
  }
  const xPositions = page
    ? [bounds.left + page.inset + 8, bounds.left + page.inset + page.width * 0.35]
    : [rootBounds.left + 8, rootBounds.left + rootBounds.width * 0.35]
  for (let y = bounds.top + 8; y < bounds.bottom - 6; y += 10) {
    for (const x of xPositions) {
      const caret = ownerDocument.caretPositionFromPoint?.(x, y)
      const caretRange = caret ? null : ownerDocument.caretRangeFromPoint?.(x, y)
      const node = caret?.offsetNode ?? caretRange?.startContainer
      if (!node || !root.contains(node)) continue
      const range = ownerDocument.createRange()
      range.selectNodeContents(root)
      try {
        range.setEnd(node, caret?.offset ?? caretRange?.startOffset ?? 0)
      } catch {
        continue
      }
      return range.toString().length
    }
  }
  const maxScrollTop = Math.max(1, viewport.scrollHeight - viewport.clientHeight)
  return Math.round(characterCount * viewport.scrollTop / maxScrollTop)
}
