export type NoteBodyFormat = 'html' | 'markdown' | 'plate'

export type NoteBodyTool =
  | { kind: 'document'; format: 'html' | 'markdown' | 'plain-text' }
  | { kind: 'link'; url: string }
  | { kind: 'source-link'; url: string }

const HTTP_URL_RE = /https?:\/\/[^\s<>"']+/gi
const HTML_ANCHOR_RE = /<a\b[^>]*\bhref\s*=\s*["']([^"']+)["'][^>]*>[\s\S]*?<\/a>/gi
const WEEKLY_ISSUE_URL_RE = /^https:\/\/github\.com\/ruanyf\/weekly\/blob\/master\/docs\/issue-\d+\.md(?:[?#]|$)/i

function linkTool(url: string): NoteBodyTool {
  // 周刊日记的单独链接是阅读入口。已有摘抄仍走文档阅读。
  return { kind: WEEKLY_ISSUE_URL_RE.test(url) ? 'source-link' : 'link', url }
}

function decodeHtmlEntities(value: string) {
  return value
    .replace(/&amp;/g, '&')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
}

function cleanHttpUrl(value: string) {
  const trimmed = decodeHtmlEntities(value).trim().replace(/[)\]}>.,;!?，。；：！？]+$/g, '')
  try {
    const parsed = new URL(trimmed)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : ''
  } catch {
    return ''
  }
}

function htmlText(source: string) {
  return decodeHtmlEntities(source)
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(?:p|div|li|blockquote|h[1-6])\s*>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function singleHtmlAnchor(source: string) {
  const anchors = Array.from(source.matchAll(HTML_ANCHOR_RE))
  if (anchors.length !== 1) return ''
  const outsideAnchorText = source
    .replace(HTML_ANCHOR_RE, ' ')
    .replace(/<br\s*\/?>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;|&#160;/gi, ' ')
    .trim()
  return outsideAnchorText ? '' : cleanHttpUrl(anchors[0]?.[1] ?? '')
}

function markdownSingleLink(source: string) {
  const match = source.trim().match(/^\[[^\]\n]+\]\(\s*(https?:\/\/[^\s)]+)(?:\s+["'][^"']*["'])?\s*\)$/)
  return cleanHttpUrl(match?.[1] ?? '')
}

/**
 * 正文工具的选题规则先于编辑器选择，节点数据本身保持原格式。
 *
 * 单个外链是文章阅读工具；其余内容进入文档阅读工具。HTML 中一个独立
 * `<a>` 的标签文字可以不是 URL，这仍是链接型正文。
 */
export function detectNoteBodyTool(format: NoteBodyFormat | undefined, source: string): NoteBodyTool {
  const formatType = format ?? 'html'
  const content = (source ?? '').trim()
  if (!content) return { kind: 'document', format: toReaderFormat(formatType) }

  if (formatType === 'html') {
    const href = singleHtmlAnchor(content)
    if (href) return linkTool(href)
  }

  if (formatType === 'markdown') {
    const markdownUrl = markdownSingleLink(content)
    if (markdownUrl) return linkTool(markdownUrl)
  }

  const plainText = formatType === 'html' ? htmlText(content) : decodeHtmlEntities(content)
  const urls = (plainText.match(HTTP_URL_RE) ?? [])
    .map(url => cleanHttpUrl(url))
    .filter(Boolean)
  if (urls.length === 1) {
    const residual = plainText
      .replace(HTTP_URL_RE, '')
      .replace(/[()[\]{}<>.,;:!?，。；：！？"'“”‘’]+/g, '')
      .trim()
    if (!residual) return linkTool(urls[0])
  }

  return { kind: 'document', format: toReaderFormat(formatType) }
}

function toReaderFormat(format: NoteBodyFormat): 'html' | 'markdown' | 'plain-text' {
  return format === 'markdown' ? 'markdown' : 'html'
}
