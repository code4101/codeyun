/** 页首与正文共用当前论文的已核实作者映射；只替换译文文字，保留原文和 HTML 属性。 */
export interface VerifiedAuthorName { zh?: string | null; id?: string }

export function localizeAuthorNames(html: string, authors: Record<string, VerifiedAuthorName>, doc: Document = document): string {
  const entries = Object.entries(authors).filter(([name, author]) => name && author.zh && author.zh !== name)
    .sort((a, b) => b[0].length - a[0].length)
  if (!entries.length || !entries.some(([name]) => html.includes(name))) return html
  const names = new Map(entries)
  const pattern = new RegExp(`(?<![A-Za-z])(?:${entries.map(([name]) => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})(?![A-Za-z])`, 'g')
  const template = doc.createElement('template')
  template.innerHTML = html
  const walker = doc.createTreeWalker(template.content, 4 /* SHOW_TEXT */)
  const nodes: Text[] = []
  while (walker.nextNode()) nodes.push(walker.currentNode as Text)
  for (const node of nodes) {
    if (node.parentElement?.closest('code, pre, script, style, [data-paper-author]')) continue
    const text = node.data
    const matches = [...text.matchAll(pattern)]
    if (!matches.length) continue
    const fragment = doc.createDocumentFragment()
    let start = 0
    for (const match of matches) {
      const at = match.index!, name = match[0], author = names.get(name)!
      fragment.append(doc.createTextNode(text.slice(start, at)))
      const span = doc.createElement('span')
      span.dataset.paperAuthor = author.id || name
      span.title = name
      span.textContent = author.zh!
      fragment.append(span)
      start = at + name.length
    }
    fragment.append(doc.createTextNode(text.slice(start)))
    node.replaceWith(fragment)
  }
  return template.innerHTML
}
