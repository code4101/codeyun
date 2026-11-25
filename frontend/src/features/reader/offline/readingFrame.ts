function expression(query: string) {
  return new RegExp(query.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&').split('').join('\\s*'), 'gi')
}

export function highlightText(text: string, query: string) {
  const parts: { text: string; match: boolean }[] = []
  let cursor = 0
  if (query.trim()) for (const match of text.matchAll(expression(query))) {
    parts.push({ text: text.slice(cursor, match.index), match: false }, { text: match[0], match: true })
    cursor = match.index! + match[0].length
  }
  parts.push({ text: text.slice(cursor), match: false })
  return parts
}

function textNodes(root: HTMLElement | null) {
  const nodes: Text[] = []
  if (!root) return nodes
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  while (walker.nextNode()) if (!walker.currentNode.parentElement?.closest('style,script')) nodes.push(walker.currentNode as Text)
  return nodes
}

function highlightHtml(html: string, query: string) {
  if (!query.trim()) return html
  const doc = new DOMParser().parseFromString(html, 'text/html')
  for (const node of textNodes(doc.body)) {
    const parts = highlightText(node.data, query)
    if (parts.length === 1) continue
    const fragment = doc.createDocumentFragment()
    for (const part of parts) {
      if (!part.match) fragment.append(part.text)
      else {
        const mark = doc.createElement('mark')
        mark.textContent = part.text
        fragment.append(mark)
      }
    }
    node.replaceWith(fragment)
  }
  return doc.head.innerHTML + doc.body.innerHTML
}

export function readingDocument(html: string, fontSize: number, query = '') {
  return `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: blob:; media-src data: blob:; font-src data: blob:; style-src 'unsafe-inline'"><style>html{scroll-behavior:auto}body{margin:0;padding:24px;line-height:1.85;font-family:system-ui,sans-serif;font-size:${fontSize}px;color:#292d35;background:#fff}img,svg,video{max-width:100%;height:auto}table{max-width:100%;overflow:auto}pre{white-space:pre-wrap;overflow-wrap:anywhere}a{color:#356283}mark{background:#ffe78b}#offline-content{max-width:900px;margin:auto;overflow-wrap:anywhere}</style></head><body><div id="offline-content">${highlightHtml(html, query)}</div></body></html>`
}

export function captureReadingOffset(doc: Document) {
  let total = 0
  for (const node of textNodes(doc.getElementById('offline-content'))) {
    const range = doc.createRange()
    range.selectNodeContents(node)
    const rect = range.getBoundingClientRect()
    if (rect.height > 0 && rect.bottom > 24) {
      let low = 0, high = node.length
      while (low < high) {
        const middle = Math.floor((low + high) / 2)
        range.setStart(node, middle)
        range.setEnd(node, Math.min(node.length, middle + 1))
        if (range.getBoundingClientRect().bottom <= 24) low = middle + 1
        else high = middle
      }
      return total + low
    }
    total += node.length
  }
  return undefined
}

export function restoreReadingOffset(doc: Document, offset: number) {
  if (offset <= 0) { doc.defaultView?.scrollTo(0, 0); return }
  let remaining = offset
  for (const node of textNodes(doc.getElementById('offline-content'))) {
    if (remaining <= node.length) {
      const range = doc.createRange()
      range.setStart(node, remaining)
      range.setEnd(node, Math.min(node.length, remaining + 1))
      doc.defaultView?.scrollTo(0, range.getBoundingClientRect().top + (doc.defaultView.scrollY ?? 0) - 24)
      return
    }
    remaining -= node.length
  }
}
