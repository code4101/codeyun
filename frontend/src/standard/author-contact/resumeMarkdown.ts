import { renderRichTextDocument } from '@/components/rich-text/document'
import type { ResumeEntry } from './resume'

const { Segmenter } = Intl as typeof Intl & {
  Segmenter?: new (locale: string, options: { granularity: 'word' }) => {
    segment: (text: string) => Iterable<{ segment: string }>
  }
}
const segmenter = Segmenter ? new Segmenter('zh-CN', { granularity: 'word' }) : null

export function renderResumeMarkdown(entry: ResumeEntry, content: string) {
  const html = renderRichTextDocument({
    id: entry.id, title: entry.title, content, format: 'markdown', capabilities: { canEdit: false },
  })
  if (!segmenter) return html
  // Keep Chinese words together in the reading copy without changing Markdown or explicit breaks.
  const template = document.createElement('template')
  template.innerHTML = html
  const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT)
  const nodes: Text[] = []
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (node.parentElement?.closest('p, li') && !node.parentElement.closest('pre, code, .katex, button')
        && /\p{Script=Han}/u.test(node.data)) nodes.push(node)
  }
  for (const node of nodes) {
    const fragment = document.createDocumentFragment()
    for (const { segment } of segmenter.segment(node.data)) {
      if (/^\p{Script=Han}{2,8}$/u.test(segment)) {
        const word = document.createElement('span')
        word.className = 'reading-word'
        word.textContent = segment
        fragment.append(word)
      } else fragment.append(segment)
    }
    node.replaceWith(fragment)
  }
  return template.innerHTML
}
