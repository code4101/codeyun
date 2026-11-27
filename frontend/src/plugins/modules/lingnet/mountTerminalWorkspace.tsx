import React from 'react'
import { defineComponent, h, onBeforeUnmount, onMounted, onScopeDispose, ref, watch, watchPostEffect, type PropType } from 'vue'
import { useApi, type Session } from '@lingnet/api'
import { createSessionFeedback } from '@lingnet/chat/feedbackState'
import { injectSessionExcerpts } from '@lingnet/chat/sessionExcerpts'
import { createBrowserTerminalSession } from '@lingnet/terminalSessionBrowser'
import { useUiFeedback } from '@lingnet/uiFeedback'
import LingnetTerminalWorkspace, { type TerminalSnapshot } from './LingnetTerminalWorkspace'
import { lingnetPortalBatch } from './lingnetPortalBatch'

/** Mount the React terminal inside the remaining Vue sessions shell. */
export function terminalWorkspaceView(signal: AbortSignal) {
  const batch = lingnetPortalBatch(signal)
  return defineComponent({
    props: { session: { type: Object as PropType<Session>, required: true } },
    setup(props) {
      const host = ref<HTMLElement>()
      const api = useApi()
      const uiFeedback = useUiFeedback()
      const excerpts = injectSessionExcerpts()
      let disposed = false
      let committed: TerminalSnapshot | undefined
      const waiting = new Set<() => void>()
      function releaseWaiters() {
        for (const resolve of waiting) resolve()
        waiting.clear()
      }
      // Pagination and follow-to-bottom measure the scroll container after the new history is committed.
      function afterRender() {
        if (disposed || committed === state.getSnapshot()) return Promise.resolve()
        return new Promise<void>(resolve => waiting.add(resolve))
      }
      function onCommit(view: TerminalSnapshot) {
        committed = view
        if (view === state.getSnapshot()) releaseWaiters()
      }
      const readSession = () => ({ ...props.session, replaces: props.session.replaces?.slice() })
      const state = createBrowserTerminalSession(readSession(), { api, feedback: uiFeedback, afterRender })
      const feedback = createSessionFeedback(api, 'claude-code')
      watch(readSession, session => {
        state.updateSession(session)
        feedback.setSession(session.id)
      }, { flush: 'sync', immediate: true })
      onMounted(state.start)
      onScopeDispose(() => {
        disposed = true
        state.dispose()
        feedback.dispose()
        releaseWaiters()
      })
      watchPostEffect(() => {
        if (!host.value) return
        batch.set(host.value, <LingnetTerminalWorkspace state={state} api={api} uiFeedback={uiFeedback} feedback={feedback}
          signal={signal} onCommit={onCommit}
          excerpts={excerpts && { available: !!excerpts.key.value, saved: excerpts.saved.value, ensure: excerpts.ensure, toggle: excerpts.toggle }} />)
      })
      onBeforeUnmount(() => { if (host.value) batch.remove(host.value) })
      return () => h('div', { ref: host, style: 'display: contents' })
    },
  })
}
