import { toHtml } from 'hast-util-to-html'
import type { Element, Root, RootContent } from 'hast'
import type { Root as MarkdownRoot } from 'mdast'
import type { VFile } from 'vfile'
import rehypeKatex from 'rehype-katex'
import rehypeRaw from 'rehype-raw'
import rehypeSanitize, { defaultSchema } from 'rehype-sanitize'
import remarkBreaks from 'remark-breaks'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'
import remarkRehype from 'remark-rehype'
import { unified } from 'unified'
import { fixCjkEmphasis } from '@/lib/lingnet/chat/cjkEmphasis'
import { localPath } from '@/lib/lingnet/chat/localFiles'

const inlineImage = /^data:image\/(?:png|jpe?g|gif|webp|bmp);base64,[a-z0-9+/=]+$/i
const schema = {
  ...defaultSchema,
  attributes: { ...defaultSchema.attributes,
    a: [...(defaultSchema.attributes?.a ?? []), 'dataLingnetLocalFile', 'dataLingnetResource'],
    img: [...(defaultSchema.attributes?.img ?? []), 'dataLingnetLocalFile', 'dataLingnetResource'],
  },
  protocols: { ...defaultSchema.protocols, src: ['http', 'https', 'data'] },
}

function forElements(node: Root | RootContent, visit: (element: Element) => void) {
  if (node.type === 'element') visit(node)
  if ('children' in node) for (const child of node.children) forElements(child, visit)
}

export type MarkdownResource = { url?: string; title?: string } & (
  { kind: 'link' } | { kind: 'image'; alt?: string }
)
export interface MarkdownResourcePolicy {
  prepareMarkdown?(tree: MarkdownRoot): void
  resolve(url: string, kind: MarkdownResource['kind']): { url?: string; external?: boolean; widget?: boolean } | undefined
}

/** Local paths become inert before HTML is mounted. The message host resolves them using the session's authenticated API. */
function prepareLinks({ localFiles }: { localFiles: boolean }) {
  return (tree: Root, file: VFile) => forElements(tree, ({ tagName, properties }) => {
    delete properties.dataLingnetLocalFile
    delete properties.dataLingnetResource
    if (typeof properties.src === 'string' && /^\s*data:/i.test(properties.src)
      && (tagName !== 'img' || !inlineImage.test(properties.src))) delete properties.src
    const attribute = tagName === 'a' ? 'href' : tagName === 'img' ? 'src' : undefined
    if (!attribute) return
    const value = properties[attribute]
    if (typeof value !== 'string') return
    const resolver = file.data.resourcePolicy as MarkdownResourcePolicy | undefined
    const resolved = resolver?.resolve(value, attribute === 'href' ? 'link' : 'image')
    // Keep this marker through sanitization. A host replacement inherits only
    // the sanitized URL and attributes, even when the source contains raw HTML.
    if (resolved) {
      properties.dataLingnetResource = resolved.external ? resolved.widget ? 'external-widget' : 'external' : resolved.widget ? 'widget' : 'mapped'
      if (resolved.url === undefined) delete properties[attribute]
      else properties[attribute] = resolved.url
      return
    }
    const path = localFiles ? localPath(value) : undefined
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

export type MarkdownCode = { kind: 'code'; source: string; language: string }
export type MarkdownWidget = MarkdownCode | MarkdownResource
export interface MarkdownBlock { html: string; widgets: MarkdownWidget[] }

export function renderMarkdownBlocks(text: string, localFiles: boolean, namespace: string,
  resourcePolicy?: MarkdownResourcePolicy): MarkdownBlock[] {
  const renderer = localFiles ? reply : notes
  const source = renderer.parse(fixCjkEmphasis(text))
  resourcePolicy?.prepareMarkdown?.(source)
  const tree = renderer.runSync(source, { data: { resourcePolicy } }) as Root
  return tree.children.filter(node => node.type !== 'text' || !!node.value.trim()).map(node => {
    const widgets: MarkdownWidget[] = []
    forElements(node, element => {
      // Widgets receive plain source extracted after sanitization. Markdown cannot mount its own React widgets.
      const resource = element.properties.dataLingnetResource
      if (typeof resource === 'string' && (element.tagName === 'a' || element.tagName === 'img')) {
        delete element.properties.dataLingnetResource
        const { href, src, title, alt } = element.properties
        const widget = resource === 'widget' || resource === 'external-widget'
        const slot = { dataLingnetWidget: `${namespace}-${widgets.length}` }
        const name = typeof title === 'string' ? title : undefined
        if (element.tagName === 'img' && widget) {
          widgets.push({ kind: 'image', title: name, url: typeof src === 'string' ? src : undefined, alt: typeof alt === 'string' ? alt : undefined })
          element.tagName = 'span'
          element.properties = slot
        } else if (element.tagName === 'a') {
          if (typeof href !== 'string') element.tagName = 'span'
          else {
            if (resource === 'external' || resource === 'external-widget') {
              element.properties.target = '_blank'
              element.properties.rel = ['noreferrer']
            }
            if (widget) {
              widgets.push({ kind: 'link', title: name, url: href })
              // Keep the sanitized inline link children, including any images.
              const link = { ...element }
              element.tagName = 'span'
              element.properties = {}
              element.children = [link, { type: 'element', tagName: 'span', properties: slot, children: [] }]
            }
          }
        }
        return
      }
      if (element.tagName !== 'pre') return
      const code = element.children[0]
      if (code?.type !== 'element' || code.tagName !== 'code' || !code.children.every(child => child.type === 'text')) return
      const language = (Array.isArray(code.properties.className) ? code.properties.className : [])
        .map(String).find(name => name.startsWith('language-'))?.slice('language-'.length) ?? ''
      const source = code.children.map(child => child.value).join('')
      element.tagName = 'div'
      element.properties = { dataLingnetWidget: `${namespace}-${widgets.length}` }
      element.children = []
      widgets.push({ kind: 'code', source, language })
    })
    return { html: toHtml(node), widgets }
  })
}
