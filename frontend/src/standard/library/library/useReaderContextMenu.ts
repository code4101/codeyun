import { inject, onBeforeUnmount } from 'vue'
import { readerCentralViewContext } from './readerWorkspaceContext'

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

/** 阅读正文保留自己的标注和原生编辑菜单，工作区负责阅读菜单。 */
export function useReaderContextMenu(readActions: () => ReaderContextMenuActions = () => ({})) {
  const centralView = inject(readerCentralViewContext, null)
  onBeforeUnmount(() => {
    if (centralView?.contextMenu.value?.readActions === readActions) centralView.contextMenu.value = null
  })
  return (event: MouseEvent) => {
    if (!centralView || event.defaultPrevented ||
      (event.target instanceof Element && event.target.closest('textarea, input, [contenteditable="true"]'))) return
    event.preventDefault()
    const focused = document.activeElement
    centralView.contextMenu.value = {
      x: event.clientX,
      y: event.clientY,
      origin: focused instanceof HTMLElement ? focused : null,
      readActions,
    }
  }
}
