import { selectionToolbarPosition } from './selectionToolbarPosition.ts'

export function positionSelectionToolbar(element: HTMLElement | null, menu: HTMLElement | null, visible: boolean) {
  const selection = element?.ownerDocument.defaultView?.getSelection()
  if (!element || !menu || !visible || !selection?.rangeCount || selection.isCollapsed) return null
  const window = element.ownerDocument.defaultView!
  const range = selection.getRangeAt(0)
  if (!element.contains(range.commonAncestorContainer)) return null
  const readerStyle = window.getComputedStyle(element)
  for (const name of ['--reader-border', '--reader-surface', '--reader-text', '--reader-hover', '--reader-active-text']) {
    menu.style.setProperty(name, readerStyle.getPropertyValue(name))
  }
  const vv = window.visualViewport
  const viewport = {
    left: vv?.offsetLeft ?? 0, top: vv?.offsetTop ?? 0,
    right: (vv?.offsetLeft ?? 0) + (vv?.width ?? window.innerWidth),
    bottom: (vv?.offsetTop ?? 0) + (vv?.height ?? window.innerHeight),
  }
  // A page can be scrolled, column-clipped or docked in a narrow pane. Only
  // anchor to the portion of text that the reader can actually see.
  for (let node: HTMLElement | null = element; node; node = node.parentElement) {
    const css = window.getComputedStyle(node)
    const bounds = node.getBoundingClientRect()
    if (/(auto|scroll|hidden|clip)/.test(css.overflowX)) {
      viewport.left = Math.max(viewport.left, bounds.left)
      viewport.right = Math.min(viewport.right, bounds.right)
    }
    if (/(auto|scroll|hidden|clip)/.test(css.overflowY)) {
      viewport.top = Math.max(viewport.top, bounds.top)
      viewport.bottom = Math.min(viewport.bottom, bounds.bottom)
    }
  }
  const backwards = selection.focusNode === range.startContainer && selection.focusOffset === range.startOffset
  const point = selectionToolbarPosition(Array.from(range.getClientRects()), viewport, menu.getBoundingClientRect(), backwards)
  return point ? { left: `${point.left}px`, top: `${point.top}px` } : null
}

/** Mouse, keyboard, and native touch handles share the same Selection lifecycle. */
export function observeSelectionToolbar(
  document: Document,
  toolbar: () => HTMLElement | null,
  update: () => void,
  position: () => void,
) {
  const window = document.defaultView!
  let timer: ReturnType<typeof setTimeout> | undefined
  let touchUntil = 0
  const removeListeners: Array<() => void> = []
  function schedule(delay = 0) {
    clearTimeout(timer)
    timer = setTimeout(update, delay)
  }
  function completed(event: Event) {
    if (event.target instanceof Node && toolbar()?.contains(event.target)) return
    schedule()
  }
  function listen(target: EventTarget, name: string, handler: EventListener, capture = false) {
    target.addEventListener(name, handler, { capture, passive: true })
    removeListeners.push(() => target.removeEventListener(name, handler, capture))
  }
  listen(document, 'selectionchange', () => schedule(100))
  listen(document, 'pointerdown', event => {
    if ((event as PointerEvent).pointerType === 'touch') touchUntil = Date.now() + 1000
  }, true)
  listen(document, 'touchstart', () => { touchUntil = Date.now() + 1000 }, true)
  listen(document, 'touchend', event => { touchUntil = Date.now() + 1000; completed(event) })
  listen(document, 'pointerup', completed)
  listen(document, 'keyup', completed)
  listen(document, 'scroll', position, true)
  listen(window, 'resize', position)
  if (window.visualViewport) {
    listen(window.visualViewport, 'resize', position)
    listen(window.visualViewport, 'scroll', position)
  }
  return {
    dispose() { clearTimeout(timer); removeListeners.forEach(remove => remove()) },
    isTouchMouseEvent: () => Date.now() < touchUntil,
  }
}
