import { TextLayer } from 'pdfjs-dist'
import { observeSelectionToolbar, positionSelectionToolbar } from '@/components/rich-text/selectionToolbar'
import { getPdfPageOcr, type PdfPageOcr } from '@/api/pdfDocuments'
import { createLibraryAnnotation, deleteLibraryAnnotation, fetchLibraryAnnotations, updateLibraryAnnotation,
  type LibraryAnnotation } from '@/api/libraryAnnotations'
import { applyPdfAnnotations } from './pdfAnnotationMarks'
import { renderOcrSelection, formatOcrSelection } from './ocrTextLayer'
import { createOcrHitTest, type TextCaret } from './ocrSelectionHitTest'
import { joinHighlightRects, type HighlightRect } from './pageTextSearch'
import type { PdfTextSurface } from './PdfRenderedPage'

type SelectionQuote = { quoteText: string; prefixText: string; suffixText: string; startOffset: number; endOffset: number }
export interface AnnotationView {
  selection: SelectionQuote | null
  rects: HighlightRect[]
  status: 'idle' | 'loading' | 'error'
}
export const EMPTY_ANNOTATION_VIEW: AnnotationView = { selection: null, rects: [], status: 'idle' }

function rangeOffset(root: HTMLElement, range: Range) {
  const before = root.ownerDocument.createRange()
  before.selectNodeContents(root)
  before.setEnd(range.startContainer, range.startOffset)
  return before.toString().length
}

export function createPdfTextAnnotationController(root: HTMLElement, toolbar: () => HTMLElement | null,
  identity: Pick<PdfTextSurface, 'pdfId' | 'pageNumber' | 'sourceRevision'>, ownerId: number | undefined,
  publish: (view: AnnotationView) => void, textReady: NonNullable<PdfTextSurface['onTextReady']>) {
  const document = root.ownerDocument
  const window = document.defaultView!
  const abort = new AbortController()
  const { pdfId, pageNumber, sourceRevision } = identity
  const chapterId = `page:${pageNumber}`
  let state = EMPTY_ANNOTATION_VIEW
  let surface: PdfTextSurface | undefined
  let annotations: LibraryAnnotation[] = []
  let pendingListChanges: Map<string, LibraryAnnotation | null> | null = new Map()
  let dirtyMarks = false
  let rendered = false
  let gesture: { x: number; y: number; moved: boolean } | null = null
  let suppressClick = false
  let hitTest: ReturnType<typeof createOcrHitTest> | null = null
  let dragAnchor: TextCaret | null = null
  let ocr: PdfPageOcr | null = null
  let renderAbort: AbortController | undefined
  let task: TextLayer | undefined
  let retry: number | undefined
  let attempts = 0

  function set(patch: Partial<AnnotationView>) {
    const next = { ...state, ...patch }
    if (next.selection === state.selection && next.rects === state.rects && next.status === state.status) return
    state = next
    if (!abort.signal.aborted) publish(next)
  }

  function selectedRange() {
    const selection = window.getSelection()
    if (!selection?.rangeCount) return null
    const range = selection.getRangeAt(0)
    return root.contains(range.commonAncestorContainer) ? range : null
  }

  function refreshMarks() {
    if (!rendered || !dirtyMarks) return
    const range = selectedRange()
    if (gesture || (range && !range.collapsed)) return
    dirtyMarks = false
    applyPdfAnnotations(root, annotations)
    textReady(root)
  }

  function position() {
    const element = toolbar()
    if (!element) return
    const point = positionSelectionToolbar(root, element, Boolean(state.selection))
    Object.assign(element.style, point ? { ...point, visibility: 'visible' } : { visibility: 'hidden' })
  }

  function showSelection() {
    const range = selectedRange()
    if (!range || range.collapsed) {
      set({ selection: null })
      return false
    }
    const quoteText = range.toString()
    if (!quoteText.trim()) { set({ selection: null }); return false }
    if (!ownerId) return false
    const source = root.textContent ?? ''
    const startOffset = rangeOffset(root, range)
    const endOffset = startOffset + quoteText.length
    set({ selection: { quoteText, startOffset, endOffset,
      prefixText: source.slice(Math.max(0, startOffset - 48), startOffset), suffixText: source.slice(endOffset, endOffset + 48) } })
    return true
  }

  function paintSelection() {
    const range = selectedRange()
    if (!range || range.collapsed) {
      if (state.selection || state.rects.length) set({ selection: null, rects: [] })
      refreshMarks()
      return
    }
    if (gesture && state.selection) set({ selection: null })
    const bounds = root.getBoundingClientRect()
    set({ rects: joinHighlightRects(Array.from(range.getClientRects()).filter(rect => rect.width > 0 && rect.height > 0)
      .map(rect => ({ x: rect.left - bounds.left, y: rect.top - bounds.top, width: rect.width, height: rect.height }))) })
  }

  const observers = observeSelectionToolbar(document, toolbar, () => { if (!gesture) showSelection() }, position)

  function ocrViewport(viewport: PdfTextSurface['viewport'], result: PdfPageOcr) {
    return surface?.imageAligned ? { width: viewport.width, height: viewport.height, rotation: result.geometry.rotation } : viewport
  }

  function beginSelection(event: MouseEvent) {
    if (observers.isTouchMouseEvent() || event.button !== 0 || (event.target instanceof Node && toolbar()?.contains(event.target))) return
    const inside = event.target instanceof Node && root.contains(event.target)
    const selection = window.getSelection()
    const previous = selectedRange()
    const previousAnchor = event.shiftKey && previous && selection?.anchorNode?.nodeType === Node.TEXT_NODE
      ? { node: selection.anchorNode as Text, offset: selection.anchorOffset } : null
    if (state.selection || state.rects.length) set({ selection: null, rects: [] })
    suppressClick = false
    if (!event.shiftKey && event.detail <= 1 && previous) selection?.removeAllRanges()
    gesture = null
    hitTest = null
    dragAnchor = null
    if (!event.shiftKey) refreshMarks()
    if (!inside) return
    gesture = { x: event.clientX, y: event.clientY, moved: false }
    if (event.detail <= 1 && ocr && surface && root.querySelector('.ocr-selectable-text')) {
      hitTest = createOcrHitTest(root, ocr.geometry, ocrViewport(surface.viewport, ocr))
      const caret = hitTest(event.clientX, event.clientY)
      if (caret) {
        event.preventDefault()
        dragAnchor = previousAnchor ?? caret
        selection?.setBaseAndExtent(dragAnchor.node, dragAnchor.offset, caret.node, caret.offset)
      }
    }
  }

  function moveSelection(event: MouseEvent) {
    if (gesture && Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) > 3) gesture.moved = true
    if (!gesture || !dragAnchor || !hitTest) return
    event.preventDefault()
    const caret = hitTest(event.clientX, event.clientY)
    if (caret) window.getSelection()?.setBaseAndExtent(dragAnchor.node, dragAnchor.offset, caret.node, caret.offset)
  }

  function finishSelection(event: MouseEvent) {
    if (event.button !== 0 || !gesture) return
    moveSelection(event)
    suppressClick = gesture.moved
    gesture = null
    hitTest = null
    dragAnchor = null
    paintSelection()
    showSelection()
  }

  function cancelSelection() {
    gesture = null
    hitTest = null
    dragAnchor = null
    if (state.selection || state.rects.length) set({ selection: null, rects: [] })
  }

  function copy(event: ClipboardEvent) {
    const range = selectedRange()
    if (!ocr || !root.querySelector('.ocr-selectable-text') || !range || range.collapsed || !event.clipboardData) return
    const start = rangeOffset(root, range)
    event.clipboardData.setData('text/plain', formatOcrSelection(root, start, start + range.toString().length, ocr))
    event.preventDefault()
  }

  function cancelRender() {
    window.clearTimeout(retry)
    renderAbort?.abort()
    task?.cancel()
    task = undefined
  }

  async function render() {
    if (!surface || abort.signal.aborted) return
    const { textContent, viewport, preferOcr } = surface
    cancelRender()
    const controller = new AbortController()
    renderAbort = controller
    const { signal } = controller
    if (selectedRange()) window.getSelection()?.removeAllRanges()
    cancelSelection()
    rendered = false
    textReady(null)
    root.replaceChildren()
    const usingOcr = preferOcr || !textContent.items.some(item => 'str' in item && item.str.trim())
    set({ status: usingOcr ? 'loading' : 'idle' })
    try {
      if (usingOcr) {
        // PDF.js owns these root dimensions while painting native text.
        root.style.removeProperty('width')
        root.style.removeProperty('height')
        root.style.removeProperty('--min-font-size')
        root.removeAttribute('data-main-rotation')
        const result = ocr ?? await getPdfPageOcr(pdfId, pageNumber, signal, sourceRevision)
        if (signal.aborted) return
        ocr = result
        renderOcrSelection(root, result, ocrViewport(viewport, result))
      } else {
        if (!('clone' in viewport)) return
        const layer = new TextLayer({ textContentSource: textContent, container: root, viewport })
        task = layer
        await layer.render()
      }
      if (signal.aborted) return
      attempts = 0
      set({ status: 'idle' })
      rendered = true
      dirtyMarks = false
      applyPdfAnnotations(root, annotations)
      textReady(root)
    } catch {
      if (signal.aborted) return
      set({ status: 'error' })
      if (usingOcr && attempts < 2) {
        attempts++
        retry = window.setTimeout(() => { void render() }, attempts * 3000)
      }
    }
  }

  if (ownerId) {
    // Merge writes made while the initial read was in flight.
    void fetchLibraryAnnotations('pdf', String(pdfId), chapterId, abort.signal).then(rows => {
      if (abort.signal.aborted || !pendingListChanges) return
      const merged = new Map(rows.map(row => [row.id, row]))
      for (const [id, row] of pendingListChanges) {
        if (row) merged.set(id, row)
        else merged.delete(id)
      }
      annotations = [...merged.values()]
      dirtyMarks = true
      refreshMarks()
    }).catch(() => {}).finally(() => { pendingListChanges = null })
  }

  function annotationAt(target: EventTarget | null) {
    const mark = target instanceof Element ? target.closest<HTMLElement>('[data-annotation-id]') : null
    return annotations.find(annotation => annotation.id === mark?.dataset.annotationId)
  }

  function changed(id: string, entry: LibraryAnnotation | null, previousSelection?: SelectionQuote) {
    if (abort.signal.aborted) return
    pendingListChanges?.set(id, entry)
    annotations = annotations.filter(item => item.id !== id)
    if (entry) annotations.push(entry)
    if (previousSelection && state.selection?.startOffset === previousSelection.startOffset
      && state.selection.endOffset === previousSelection.endOffset && !gesture) {
      if (selectedRange()) window.getSelection()?.removeAllRanges()
      cancelSelection()
    }
    dirtyMarks = true
    refreshMarks()
  }

  document.addEventListener('selectionchange', paintSelection)
  document.addEventListener('copy', copy)
  document.addEventListener('mousedown', beginSelection, true)
  document.addEventListener('mousemove', moveSelection, true)
  document.addEventListener('mouseup', finishSelection)
  window.addEventListener('blur', cancelSelection)

  return {
    configure(next: PdfTextSurface | null) {
      if (!next) {
        if (!surface) return
        surface = undefined
        cancelRender()
        if (selectedRange()) window.getSelection()?.removeAllRanges()
        cancelSelection()
        rendered = false
        textReady(null)
        root.replaceChildren()
        set({ status: 'idle' })
        return
      }
      surface = next
      attempts = 0
      void render()
    },
    position, showSelection, annotationAt,
    canEditSelection() { const range = selectedRange(); return !suppressClick && (!range || range.collapsed) },
    retry() { attempts = 0; void render() },
    async create(quote: SelectionQuote, commentText: string) {
      if (abort.signal.aborted || !ownerId) return
      const comment = commentText.trim()
      const created = await createLibraryAnnotation({ resource_type: 'pdf', resource_id: String(pdfId), chapter_id: chapterId,
        kind: comment ? 'comment' : 'highlight', color: 'yellow', quote_text: quote.quoteText,
        prefix_text: quote.prefixText, suffix_text: quote.suffixText, start_offset: quote.startOffset, end_offset: quote.endOffset,
        source_revision: sourceRevision, comment_text: comment })
      changed(created.id, created, quote)
    },
    async update(annotation: LibraryAnnotation, commentText: string) {
      if (abort.signal.aborted || !ownerId) return
      const result = await updateLibraryAnnotation(annotation.id, { comment_text: commentText })
      changed(result.id, result)
    },
    async remove(annotation: LibraryAnnotation) {
      if (abort.signal.aborted || !ownerId) return
      await deleteLibraryAnnotation(annotation.id)
      changed(annotation.id, null)
    },
    dispose() {
      abort.abort()
      cancelRender()
      observers.dispose()
      document.removeEventListener('selectionchange', paintSelection)
      document.removeEventListener('copy', copy)
      document.removeEventListener('mousedown', beginSelection, true)
      document.removeEventListener('mousemove', moveSelection, true)
      document.removeEventListener('mouseup', finishSelection)
      window.removeEventListener('blur', cancelSelection)
      textReady(null)
    },
  }
}
