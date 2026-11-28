import React, { useLayoutEffect, useRef, useState } from 'react'
import type { LingnetApi, Session } from '@lingnet/apiClient'
import { createSessionFeedback } from '@lingnet/chat/feedbackState'
import type { MessageExcerpts } from '@lingnet/chat/messageItemState'
import { createBrowserTerminalSession } from '@lingnet/terminalSessionBrowser'
import type { LingnetUiFeedback } from '@lingnet/uiFeedbackTypes'
import LingnetTerminalWorkspace, { type TerminalSnapshot } from './LingnetTerminalWorkspace'

interface Props {
  session: Session
  api: LingnetApi
  uiFeedback: LingnetUiFeedback
  signal: AbortSignal
  excerpts: MessageExcerpts
}

function startTerminal({ session, api, uiFeedback }: Props) {
  let disposed = false
  let committed: TerminalSnapshot | undefined
  const waiting = new Set<() => void>()
  function releaseWaiters() {
    for (const resolve of waiting) resolve()
    waiting.clear()
  }
  const state = createBrowserTerminalSession(session, { api, feedback: uiFeedback, afterRender: () => {
    if (disposed || committed === state.getSnapshot()) return Promise.resolve()
    return new Promise<void>(resolve => waiting.add(resolve))
  } })
  const feedback = createSessionFeedback(api, 'claude-code')
  feedback.setSession(session.id)
  state.start()
  return {
    state, feedback,
    onCommit(view: TerminalSnapshot) {
      committed = view
      if (view === state.getSnapshot()) releaseWaiters()
    },
    update(next: Session) {
      state.updateSession(next)
      feedback.setSession(next.id)
    },
    dispose() {
      disposed = true
      state.dispose()
      feedback.dispose()
      releaseWaiters()
    },
  }
}

/** Keep one terminal subscription across mirror selections and measure only committed history. */
export default function TerminalPane(props: Props) {
  const { api, signal, uiFeedback, session, excerpts } = props
  const latest = useRef(props)
  latest.current = props
  const [terminal, setTerminal] = useState<ReturnType<typeof startTerminal>>()
  useLayoutEffect(() => {
    if (signal.aborted) return
    const runtime = startTerminal(latest.current)
    setTerminal(runtime)
    return runtime.dispose
  }, [api, signal, uiFeedback])
  useLayoutEffect(() => { terminal?.update(session) }, [terminal, session])
  return terminal && <div style={{ display: 'contents' }}><LingnetTerminalWorkspace
    state={terminal.state} api={api} uiFeedback={uiFeedback} feedback={terminal.feedback}
    signal={signal} onCommit={terminal.onCommit} excerpts={excerpts} /></div>
}
