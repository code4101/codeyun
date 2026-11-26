import type { LinuxDoBookContent, LinuxDoBookTocItem } from '@/api/linuxDoBooks'
import { DYNAMIC_BOOK_CHARACTERS_PER_PAGE, paginateRichTextHtml, type LogicalBookPage } from './logicalBookPagination'
import { normalizeRichTextFootnotes, renderRichTextPageFootnotes, type RichTextFootnoteDefinition } from './richTextFootnotes'
import { ebookTextNodes, type EbookSearchArticle } from './ebookFullText'

interface EbookIndex {
  articleHtml: Record<string, string>
  estimatedPages: Record<string, LogicalBookPage[]>
  toc: LinuxDoBookTocItem[]
  corpus: EbookSearchArticle[]
}

function indexHeadings(html: string, anchor: string) {
  const parsed = new DOMParser().parseFromString(html, 'text/html')
  const used = new Set(Array.from(parsed.querySelectorAll('[id]'), element => element.id))
  const scope = anchor.replace(/[^a-zA-Z0-9_-]+/g, '-') || 'book'
  for (const [index, heading] of Array.from(parsed.querySelectorAll('h1,h2,h3,h4,h5,h6')).entries()) {
    if (heading.id) continue
    const base = `${scope}-heading-${index + 1}`
    let id = base
    for (let suffix = 2; used.has(id); suffix++) id = `${base}-${suffix}`
    heading.id = id
    used.add(id)
  }
  return parsed
}

function articleWithFootnotes(parsed: Document, footnotes: Record<string, RichTextFootnoteDefinition>) {
  const ordered = new Set<string>()
  const firstReferences: Record<string, string> = Object.create(null)
  for (const reference of Array.from(parsed.querySelectorAll<HTMLElement>('[data-footnote-id]'))) {
    const id = reference.dataset.footnoteId || ''
    if (!id || !footnotes[id]) continue
    ordered.add(id)
    if (reference.id && !firstReferences[id]) firstReferences[id] = reference.id
  }
  return parsed.body.innerHTML + renderRichTextPageFootnotes(Array.from(ordered, id => footnotes[id]), firstReferences)
}

/** Build one chapter index for scrolling, legacy page offsets, and whole-book search. */
export function indexEbook(book: LinuxDoBookContent, targetCharacters = DYNAMIC_BOOK_CHARACTERS_PER_PAGE): EbookIndex {
  const result: EbookIndex = { articleHtml: Object.create(null), estimatedPages: Object.create(null), toc: [], corpus: [] }
  if (typeof DOMParser === 'undefined') return result
  const parsed = new DOMParser().parseFromString(book.content_html, 'text/html')
  const articles = Array.from(parsed.querySelectorAll<HTMLElement>('article[data-article-id]'))
  const sources = articles.length ? articles : [parsed.body]
  const toc = new Map(book.toc.map(item => [item.anchor, item]))
  let absoluteOffset = 0
  for (const [index, source] of sources.entries()) {
    const anchor = articles.length ? source.dataset.articleId : `article-${book.topic_id || 'document'}`
    if (!anchor) continue
    const provided = articles.length ? toc.get(anchor) : undefined
    const heading = source.querySelector('h1,h2,h3,h4,h5,h6')?.textContent?.trim()
    const title = articles.length ? provided?.title || heading || `文章 ${index + 1}` : book.title
    result.toc.push(provided ?? { title, number: '', level: 1, anchor, parent_anchor: null, source_post_number: index + 1, inferred: false })
    const { bodyHtml, footnotes } = normalizeRichTextFootnotes(source.innerHTML.trim(), anchor)
    const withHeadings = indexHeadings(bodyHtml, anchor)
    const pages = paginateRichTextHtml(withHeadings.body.innerHTML, targetCharacters, footnotes)
      .map(page => ({ ...page, absoluteStartOffset: absoluteOffset + page.localStartOffset }))
    result.estimatedPages[anchor] = pages
    absoluteOffset += pages.reduce((sum, page) => sum + page.characterCount, 0)

    const html = articleWithFootnotes(withHeadings, footnotes)
    result.articleHtml[anchor] = html
    const searchable = new DOMParser().parseFromString(html, 'text/html')
    result.corpus.push({ anchor, title, segments: ebookTextNodes(searchable.body).map(node => node.data) })
  }
  return result
}
