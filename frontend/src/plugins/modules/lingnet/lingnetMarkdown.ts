import { toHtml } from 'hast-util-to-html'
import type { Element, Root, RootContent } from 'hast'
import rehypeKatex from 'rehype-katex'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize'
import remarkBreaks from 'remark-breaks'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import remarkRehype from 'remark-rehype'
import { unified } from 'unified'
import { fixCjkEmphasis } from '@lingnet/chat/cjkEmphasis'
import { localPath } from '@lingnet/chat/localFiles'

const inlineImage = /^data:image\/(?:png|jpe?g|gif|webp|bmp);base64,[a-z0-9+/=]+$/i
const schema = {
  ...defaultSchema,
  attributes: { ...defaultSchema.attributes,
    a: [...(defaultSchema.attributes?.a ?? []), 'dataLingnetLocalFile'],
    img: [...(defaultSchema.attributes?.img ?? []), 'dataLingnetLocalFile'],
  },
  protocols: { ...defaultSchema.protocols, src: ['http', 'https', 'data'] },
}

function forElements(node: Root | RootContent, visit: (element: Element) => void) {
  if (node.type === 'element') visit(node)
  if ('children' in node) for (const child of node.children) forElements(child, visit)
}

/** Local paths become inert before HTML is mounted. The message host resolves them using the session's authenticated API. */
function prepareLinks({ localFiles }: { localFiles: boolean }) {
  return (tree: Root) => forElements(tree, ({ tagName, properties }) => {
    delete properties.dataLingnetLocalFile
    if (typeof properties.src === 'string' && /^\s*data:/i.test(properties.src)
      && (tagName !== 'img' || !inlineImage.test(properties.src))) delete properties.src
    const attribute = tagName === 'a' ? 'href' : tagName === 'img' ? 'src' : undefined
    if (!localFiles || !attribute) return
    const value = properties[attribute]
    const path = typeof value === 'string' ? localPath(value) : undefined
    if (!path) return
    properties.dataLingnetLocalFile = path
    if (attribute === 'href') properties.href = '#'
    else delete properties.src
  })
}

function processor(localFiles: boolean) {
  return unified().use(remarkParse).use(remarkGfm).use(remarkMath).use(remarkBreaks)
    .use(remarkRehype, { allowDangerousHtml: true }).use(rehypeRaw).use(prepareLinks, { localFiles })
    .use(rehypeSanitize, schema).use(rehypeKatex, { trust: false }).freeze()
}

const reply = processor(true)
const notes = processor(false)

export type MarkdownWidget = { source: string; language: string }
export interface MarkdownBlock { html: string; widgets: MarkdownWidget[] }

export function renderMarkdownBlocks(text: string, localFiles: boolean, namespace: string): MarkdownBlock[] {
  const renderer = localFiles ? reply : notes
  const tree = renderer.runSync(renderer.parse(fixCjkEmphasis(text))) as Root
  return tree.children.filter(node => node.type !== 'text' || !!node.value.trim()).map(node => {
    const widgets: MarkdownWidget[] = []
    forElements(node, element => {
      // Widgets receive plain source extracted after sanitization. Markdown cannot mount its own React widgets.
      if (element.tagName !== 'pre') return
      const code = element.children[0]
      if (code?.type !== 'element' || code.tagName !== 'code' || !code.children.every(child => child.type === 'text')) return
      const language = (Array.isArray(code.properties.className) ? code.properties.className : [])
        .map(String).find(name => name.startsWith('language-'))?.slice('language-'.length) ?? ''
      const source = code.children.map(child => child.value).join('')
      element.tagName = 'div'
      element.properties = { dataLingnetWidget: `${namespace}-${widgets.length}` }
      element.children = []
      widgets.push({ source, language })
    })
    return { html: toHtml(node), widgets }
  })
}
