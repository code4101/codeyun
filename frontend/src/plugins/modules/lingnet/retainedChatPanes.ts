import type { ChatViewEmit, ChatViewProps } from '@lingnet/chat/chatSessionController'
import type { MessageExcerpts } from '@lingnet/chat/messageItemState'
import { lingnetPortalBatch } from './lingnetPortalBatch'
import { mountReactChatPane } from './mountReactChatPane'

interface Selection {
  key: string
  props: ChatViewProps
  emit: ChatViewEmit
}
type ChatPane = ReturnType<typeof mountReactChatPane>
type Ports = Omit<Parameters<typeof mountReactChatPane>[2], 'batch' | 'emit'>
const MAX_RETAINED_PANES = 6

/** Detach inactive panes without remounting their React tree. Evict the least recently used pane. */
export function createRetainedChatPanes(ports: Ports) {
  const { signal } = ports
  const batch = lingnetPortalBatch(signal)
  const retained = new Map<string, { host: HTMLDivElement; pane: ChatPane; selection: Selection }>()
  let visible: string | undefined
  let disposed = false

  function hide() {
    const entry = visible === undefined ? undefined : retained.get(visible)
    visible = undefined
    entry?.pane.deactivate()
    entry?.host.remove()
  }

  function dispose() {
    if (disposed) return
    disposed = true
    signal.removeEventListener('abort', dispose)
    for (const entry of retained.values()) {
      entry.pane.dispose()
      entry.host.remove()
    }
    retained.clear()
    visible = undefined
  }

  function show(target?: HTMLElement, selection?: Selection, excerpts?: MessageExcerpts) {
    if (disposed) return
    if (signal.aborted || !target || !selection) {
      hide()
      return
    }
    const { key } = selection
    if (visible !== key) hide()
    let entry = retained.get(key)
    if (entry) {
      entry.selection = selection
      entry.pane.update(selection.props, excerpts)
      if (entry.host.parentElement !== target) target.append(entry.host)
      retained.delete(key)
    } else {
      const host = document.createElement('div')
      host.style.display = 'contents'
      const emit: ChatViewEmit = (...event) => (entry?.selection ?? selection).emit(...event)
      const pane = mountReactChatPane(host, selection.props, { ...ports, batch, emit }, excerpts)
      target.append(host)
      entry = { host, pane, selection }
    }
    retained.set(key, entry)
    visible = key
    entry.pane.activate()
    if (retained.size > MAX_RETAINED_PANES) {
      const oldest = retained.keys().next().value!
      retained.get(oldest)!.pane.dispose()
      retained.delete(oldest)
    }
    return entry.pane.handle
  }

  signal.addEventListener('abort', dispose, { once: true })
  return { show, dispose }
}
