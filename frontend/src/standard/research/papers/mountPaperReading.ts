import { createApi } from '@lingnet/apiClient'
import { createChatAttachmentsApi } from '@lingnet/chatAttachmentsApi'
import type { ChatViewEmit, ChatViewProps } from '@lingnet/chat/chatSessionController'
import type { MessageAction, MessageActionRequest } from '@lingnet/chat/messageActions'
import type { AccountSession } from '@/features/account/accountSession'
import { createLingnetBinding } from '@/plugins/modules/lingnet/lingnetBinding'
import { lingnetPortalBatch } from '@/plugins/modules/lingnet/lingnetPortalBatch'
import { createLingnetUiFeedback } from '@/plugins/modules/lingnet/lingnetUiFeedback'
import { mountReactChatPane } from '@/plugins/modules/lingnet/mountReactChatPane'
import type { PaperChatSession, PaperChatSnapshot } from './paperChatSession'
import '@/directives/contextMenu.css'

function createPaperChatApi(account: AccountSession, signal: AbortSignal) {
  const binding = createLingnetBinding(account, signal)
  return { ...createApi(binding), ...createChatAttachmentsApi(binding, signal) }
}

interface ViewProps {
  state: PaperChatSnapshot
  actions: MessageAction[]
  onAction(request: MessageActionRequest): void
  onDrag(request: MessageActionRequest | null): void
}

/** The paper owns one conversation revision at a time, including its listeners and DOM. */
export function mountPaperReading(
  host: HTMLElement,
  account: AccountSession,
  session: PaperChatSession,
  initial: ViewProps,
  signal: AbortSignal,
) {
  signal.throwIfAborted()
  const api = createPaperChatApi(account, signal)
  const uiFeedback = createLingnetUiFeedback(signal)
  const batch = lingnetPortalBatch(signal)
  let view = initial
  let current: ReturnType<typeof mountReactChatPane> | undefined
  let revision: number | undefined
  let disposed = false

  const emit: ChatViewEmit = (...event) => {
    if (disposed || signal.aborted) return
    switch (event[0]) {
      case 'session': session.register(event[1], event[2], event[3]); break
      case 'changed': void session.refresh(); break
      case 'messageAction': view.onAction(event[1]); break
      case 'messageActionDrag': view.onDrag(event[1]); break
    }
  }

  function update(next: ViewProps) {
    if (disposed || signal.aborted) return
    view = next
    const { info, selection, cwd } = next.state
    if (!info) {
      current?.dispose()
      current = undefined
      return
    }
    const props: ChatViewProps = { info, sessionId: selection.id, cwd, embedded: true, messageActions: next.actions }
    if (current && revision === next.state.revision) {
      current.update(props)
      return
    }
    current?.dispose()
    current = mountReactChatPane(host, props, {
      api, uiFeedback, signal, batch, getUserId: () => account.getSnapshot().user?.id, emit,
    })
    revision = next.state.revision
  }

  function unmount() {
    if (disposed) return
    disposed = true
    signal.removeEventListener('abort', unmount)
    current?.dispose()
    current = undefined
    uiFeedback.dispose()
  }

  update(initial)
  signal.addEventListener('abort', unmount, { once: true })
  return {
    update,
    quote(text: string, source: string) { void current?.handle.addQuote({ text: text.slice(0, 4000), source }) },
    unmount,
  }
}
