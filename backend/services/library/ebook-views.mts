import type { JsonBodyProjection } from '../web/forward-python.mts'

export const ebookListPath = '/api/linux-do-books'
export const ebookDetailPath = /^\/api\/linux-do-books\/[^/]+$/

type BookSummary = Record<string, unknown> & { book_kind: string; format: string }
type BookDetail = { summary: BookSummary; body: { content_html: string; content_markdown: string; toc: unknown[] } }

function renderSummary(book: BookSummary) {
  const editsHtml = book.book_kind === 'brainstorm' || book.book_kind === 'article-collection'
  const editsSource = book.book_kind === 'ebook' && ['html', 'markdown', 'text'].includes(book.format)
  const canEdit = editsHtml || editsSource
  return {
    ...book,
    capabilities: {
      can_annotate: true,
      can_edit_content: canEdit,
      edit_mode: editsHtml ? 'html' : editsSource ? 'source' : null,
      source_policy: canEdit ? 'owned' : 'derived',
    },
  }
}

const viewDefaults = { nativeHeader: 'X-CodeYun-Ebook-View', maxBytes: 8 * 1024 * 1024, loopbackOnly: true }

export const ebookListProjection: JsonBodyProjection = {
  ...viewDefaults,
  mediaType: 'application/vnd.codeyun.ebook-list-snapshot+json',
  transform(body) { return (body as { books: BookSummary[] }).books.map(renderSummary) },
}

export const ebookDetailProjection: JsonBodyProjection = {
  ...viewDefaults,
  mediaType: 'application/vnd.codeyun.ebook-detail-snapshot+json',
  transform(body) {
    const { summary, body: content } = body as BookDetail
    return { ...renderSummary(summary), ...content }
  },
}
