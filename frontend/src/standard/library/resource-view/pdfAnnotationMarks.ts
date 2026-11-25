import type { LibraryAnnotation } from '@/api/libraryAnnotations'

function textNodes(root: HTMLElement) {
  const nodes: Text[] = []
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (node.data) nodes.push(node)
  }
  return nodes
}

function quoteOffset(source: string, annotation: LibraryAnnotation) {
  let fallback = -1
  let cursor = 0
  while (cursor <= source.length - annotation.quote_text.length) {
    const index = source.indexOf(annotation.quote_text, cursor)
    if (index < 0) break
    if (fallback < 0) fallback = index
    const prefixMatches = !annotation.prefix_text
      || source.slice(Math.max(0, index - annotation.prefix_text.length), index).endsWith(annotation.prefix_text)
    const suffixMatches = !annotation.suffix_text
      || source.slice(
        index + annotation.quote_text.length,
        index + annotation.quote_text.length + annotation.suffix_text.length,
      ).startsWith(annotation.suffix_text)
    if (prefixMatches && suffixMatches) return index
    cursor = index + Math.max(1, annotation.quote_text.length)
  }
  return fallback
}

function wrapTextRange(root: HTMLElement, start: number, end: number, annotation: LibraryAnnotation) {
  const pieces: Array<{ node: Text; start: number; end: number }> = []
  let cursor = 0
  for (const node of textNodes(root)) {
    const nodeStart = cursor
    const nodeEnd = cursor + node.data.length
    const pieceStart = Math.max(start, nodeStart)
    const pieceEnd = Math.min(end, nodeEnd)
    if (pieceEnd > pieceStart) {
      pieces.push({
        node,
        start: pieceStart - nodeStart,
        end: pieceEnd - nodeStart,
      })
    }
    cursor = nodeEnd
  }
  for (const piece of pieces.reverse()) {
    piece.node.splitText(piece.end)
    const selected = piece.node.splitText(piece.start)
    const mark = root.ownerDocument.createElement('mark')
    mark.className = `pdf-library-annotation is-${annotation.color}`
    mark.dataset.annotationId = annotation.id
    mark.title = annotation.comment_text || '高亮'
    selected.replaceWith(mark)
    mark.append(selected)
  }
}

export function applyPdfAnnotations(root: HTMLElement, annotations: LibraryAnnotation[]) {
  for (const mark of root.querySelectorAll('mark.pdf-library-annotation')) {
    mark.replaceWith(...mark.childNodes)
  }
  root.normalize()
  const text = root.textContent || ''
  const placements = annotations
    .map(annotation => ({ annotation, offset: quoteOffset(text, annotation) }))
    .filter(item => item.offset >= 0)
    .sort((left, right) => right.offset - left.offset)
  for (const item of placements) {
    wrapTextRange(
      root,
      item.offset,
      item.offset + item.annotation.quote_text.length,
      item.annotation,
    )
  }
}

