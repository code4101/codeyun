import type { LibraryAnnotation } from '@/api/libraryAnnotations'
import { renderRichTextDocument, type RichTextDocument, type RichTextSelection } from '@/components/rich-text/document'
import { matchingQuoteOffset } from '@/components/rich-text/textQuoteAnchor'
import { observeSelectionToolbar, positionSelectionToolbar } from '@/components/rich-text/selectionToolbar'
import './richTextDocumentReader.css'

export interface RichTextReaderProps {
  document: RichTextDocument | null
  annotations?: LibraryAnnotation[]
  anchorText?: string
  editable?: boolean
}

export interface RichTextReaderActions {
  linkActivate: (payload: { href: string; event: MouseEvent }) => void
  annotationCreate: (payload: { selection: RichTextSelection; withComment: boolean }) => void
  annotationActivate: (annotation: LibraryAnnotation) => void
  annotationDelete: (annotation: LibraryAnnotation) => void
  contentChange: (html: string) => void
}

function textNodes(root: HTMLElement) {
  const nodes: Text[] = []
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement
      if (!node.textContent || parent?.closest('script, style')) return NodeFilter.FILTER_REJECT
      return NodeFilter.FILTER_ACCEPT
    },
  })
  while (walker.nextNode()) nodes.push(walker.currentNode as Text)
  return nodes
}

function wrapTextRange(root: HTMLElement, start: number, end: number, annotation: LibraryAnnotation) {
  if (end <= start) return
  const nodes = textNodes(root)
  let cursor = 0
  const pieces: Array<{ node: Text; start: number; end: number }> = []
  for (const node of nodes) {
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
    mark.className = `library-annotation is-${annotation.color}`
    mark.dataset.annotationId = annotation.id
    mark.title = annotation.comment_text || '高亮'
    selected.replaceWith(mark)
    mark.append(selected)
  }
}

function selectionOffsets(root: HTMLElement, range: Range) {
  const before = root.ownerDocument.createRange()
  before.selectNodeContents(root)
  before.setEnd(range.startContainer, range.startOffset)
  const start = before.toString().length
  return { start, end: start + range.toString().length }
}

function renderAnnotations(root: HTMLElement, annotations: LibraryAnnotation[]) {
  if (!annotations.length) return
  const text = root.textContent || ''
  const placements = annotations.map(annotation => ({
    annotation,
    offset: matchingQuoteOffset(text, annotation.quote_text, annotation.prefix_text, annotation.suffix_text),
  })).filter(item => item.offset >= 0).sort((left, right) => right.offset - left.offset)
  for (const { annotation, offset } of placements) {
    wrapTextRange(root, offset, offset + annotation.quote_text.length, annotation)
  }
}

/** The document DOM stays synchronous so the workbench can measure paginated content after its render tick. */
export function mountRichTextDocumentReader(host: HTMLElement, actions: RichTextReaderActions) {
  const document = host.ownerDocument
  const root = document.createElement('article')
  root.className = 'rich-text-document-reader'
  host.append(root)
  const toolbar = document.createElement('div')
  toolbar.className = 'rich-text-selection-toolbar'
  toolbar.setAttribute('role', 'toolbar')
  toolbar.setAttribute('aria-label', '文本批注')
  toolbar.addEventListener('mousedown', event => event.preventDefault())
  toolbar.addEventListener('pointerdown', event => event.preventDefault())

  let props: RichTextReaderProps = { document: null }
  let initialized = false
  let renderedHtml = ''
  let renderedInput: Pick<RichTextDocument, 'format' | 'content'> | undefined
  let appliedAnnotations = ''
  let selected: RichTextSelection | null = null
  let observers: ReturnType<typeof observeSelectionToolbar> | undefined

  for (const [label, withComment] of [['高亮', false], ['批注', true]] as const) {
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = label
    button.addEventListener('click', () => {
      if (!selected || !props.document?.capabilities.canAnnotate || props.editable) return
      const selection = selected
      hideToolbar()
      actions.annotationCreate({ selection, withComment })
      document.defaultView?.getSelection()?.removeAllRanges()
    })
    toolbar.append(button)
  }

  function hideToolbar() {
    selected = null
    toolbar.remove()
  }

  function positionToolbar() {
    if (!toolbar.isConnected) return
    const point = positionSelectionToolbar(root, toolbar, !!selected)
    toolbar.style.visibility = point ? 'visible' : 'hidden'
    if (point) Object.assign(toolbar.style, point)
  }

  function showToolbar() {
    const selection = document.defaultView?.getSelection()
    if (props.editable || !props.document?.capabilities.canAnnotate || !selection?.rangeCount || selection.isCollapsed) {
      hideToolbar()
      return false
    }
    const range = selection.getRangeAt(0)
    const container = range.commonAncestorContainer
    const element = container.nodeType === Node.ELEMENT_NODE ? container as Element : container.parentElement
    const quoteText = range.toString()
    if (!root.contains(container) || element?.closest('.rich-text-page-footnotes') || !quoteText.trim()) {
      hideToolbar()
      return false
    }
    const pageText = root.textContent || ''
    const { start, end } = selectionOffsets(root, range)
    const prefixText = pageText.slice(Math.max(0, start - 48), start)
    const suffixText = pageText.slice(end, end + 48)
    const startOffset = Math.max(0, matchingQuoteOffset(props.anchorText || pageText, quoteText, prefixText, suffixText))
    selected = { quoteText, prefixText, suffixText, startOffset, endOffset: startOffset + quoteText.length }
    if (!toolbar.isConnected) document.body.append(toolbar)
    positionToolbar()
    return true
  }

  function findAnnotation(target: Element | null) {
    const id = target?.closest<HTMLElement>('[data-annotation-id]')?.dataset.annotationId
    return props.annotations?.find(item => item.id === id)
  }

  root.addEventListener('click', event => {
    const target = event.target instanceof Element ? event.target : null
    const href = target?.closest('a')?.getAttribute('href')
    if (props.editable) {
      if (target?.closest('a')) event.preventDefault()
      return
    }
    const annotation = findAnnotation(target)
    if (annotation) actions.annotationActivate(annotation)
    else if (href) actions.linkActivate({ href, event })
  })
  root.addEventListener('contextmenu', event => {
    if (props.editable) return
    const annotation = findAnnotation(event.target instanceof Element ? event.target : null)
    if (annotation) {
      event.preventDefault()
      actions.annotationDelete(annotation)
    } else if (showToolbar()) event.preventDefault()
  })
  root.addEventListener('input', () => {
    if (props.editable) actions.contentChange(root.innerHTML)
  })
  root.addEventListener('mouseup', showToolbar)
  root.addEventListener('keyup', showToolbar)

  function setAttribute(name: string, value: string | undefined) {
    if (value === undefined) root.removeAttribute(name)
    else root.setAttribute(name, value)
  }

  function update(next: RichTextReaderProps) {
    const idChanged = root.getAttribute('data-document-id') !== (next.document?.id ?? null)
    const editChanged = Boolean(props.editable) !== Boolean(next.editable)
    const nextHtml = !initialized || renderedInput?.content !== next.document?.content || renderedInput?.format !== next.document?.format
      ? renderRichTextDocument(next.document) : renderedHtml
    props = { ...next }
    root.classList.toggle('is-editable', !!next.editable)
    setAttribute('data-document-id', next.document?.id)
    setAttribute('data-document-revision', next.document?.revision)
    setAttribute('contenteditable', next.editable ? 'true' : undefined)
    setAttribute('role', next.editable ? 'textbox' : undefined)
    setAttribute('aria-label', next.editable ? '编辑正文' : undefined)
    setAttribute('aria-multiline', next.editable ? 'true' : undefined)
    setAttribute('spellcheck', next.editable ? 'true' : undefined)
    setAttribute('data-context-menu-native', next.editable ? undefined : '')
    if (next.editable) {
      if (!initialized || editChanged || idChanged) root.innerHTML = nextHtml
      if (editChanged) root.focus({ preventScroll: true })
    } else {
      const annotations = next.annotations ?? []
      const stamp = JSON.stringify(annotations.map(({ id, quote_text, prefix_text, suffix_text, comment_text, color }) => (
        [id, quote_text, prefix_text, suffix_text, comment_text, color]
      )))
      if (!initialized || editChanged || idChanged || nextHtml !== renderedHtml || stamp !== appliedAnnotations) {
        hideToolbar()
        root.innerHTML = nextHtml
        renderAnnotations(root, annotations)
      }
      appliedAnnotations = stamp
    }
    if (next.editable || !next.document?.capabilities.canAnnotate) {
      observers?.dispose()
      observers = undefined
      hideToolbar()
    } else {
      observers ??= observeSelectionToolbar(document, () => toolbar, showToolbar, positionToolbar)
    }
    renderedHtml = nextHtml
    renderedInput = next.document ? { content: next.document.content, format: next.document.format } : undefined
    initialized = true
  }

  return { update, dispose() { observers?.dispose(); hideToolbar(); root.remove() } }
}

