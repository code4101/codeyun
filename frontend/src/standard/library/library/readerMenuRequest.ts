type Action = () => void | Promise<void>

export interface ReaderContextMenuActions {
  font?: { increase: boolean; decrease: boolean; adjust: (delta: number) => void | Promise<void> }
  edit?: Action
  sync?: Action
  crop?: { enabled: boolean; toggle: Action }
}

export interface ReaderContextMenuRequest {
  x: number
  y: number
  origin: HTMLElement | null
  readActions: () => ReaderContextMenuActions
}

export function readerContextMenuRequest(event: MouseEvent, readActions: () => ReaderContextMenuActions): ReaderContextMenuRequest | null {
  if (event.defaultPrevented ||
    (event.target instanceof Element && event.target.closest('textarea, input, [contenteditable="true"]'))) return null
  event.preventDefault()
  const focused = document.activeElement
  return { x: event.clientX, y: event.clientY, origin: focused instanceof HTMLElement ? focused : null, readActions }
}
