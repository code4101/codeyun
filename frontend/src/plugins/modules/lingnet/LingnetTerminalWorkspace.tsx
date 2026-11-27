import React, { lazy, Suspense, useCallback, useLayoutEffect, useState, useSyncExternalStore } from 'react'
import type { SessionFeedback } from '@lingnet/chat/feedbackState'
import type { MessageExcerpts, MessageItemPorts } from '@lingnet/chat/messageItemState'
import type { createBrowserTerminalSession } from '@lingnet/terminalSessionBrowser'
import { requestErrorMessage } from '@lingnet/requestError'
import { LingnetTranscriptRows, TranscriptLoading, TranscriptRail } from './LingnetTranscriptRows'
import type { SessionQueueApi } from './LingnetSessionQueue'
import './lingnetTerminalWorkspace.css'

const Approval = lazy(() => import('./LingnetTerminalApproval'))
const Composer = lazy(() => import('./LingnetTerminalComposer'))
const Queue = lazy(() => import('./LingnetSessionQueue'))
const QueuedMessage = lazy(() => import('./LingnetQueuedMessage'))
type TerminalState = ReturnType<typeof createBrowserTerminalSession>
export type TerminalSnapshot = ReturnType<TerminalState['getSnapshot']>
const ignore = () => {}

interface ViewPorts {
  state: TerminalState
  api: SessionQueueApi & MessageItemPorts['api']
  signal: AbortSignal
  uiFeedback: MessageItemPorts['uiFeedback']
  feedback: SessionFeedback
  excerpts: MessageExcerpts | null
}

export default function LingnetTerminalWorkspace({ state, api, signal, uiFeedback, feedback, excerpts, onCommit }:
  ViewPorts & { onCommit: (view: TerminalSnapshot) => void }) {
  const view = useSyncExternalStore(state.subscribe, state.getSnapshot)
  const [scroller, setScroller] = useState<HTMLDivElement>()
  useLayoutEffect(() => onCommit(view), [view, onCommit])
  const { id, control } = view.current
  const isCurrent = () => {
    const current = state.getSnapshot().current
    return !signal.aborted && current.id === id && !!current.control
  }
  const scrollElement = useCallback((element: HTMLDivElement | null) => {
    if (!element) return
    const scroll = () => { void state.loadOlder() }
    element.addEventListener('scroll', scroll, { passive: true })
    setScroller(element)
    state.attachScroller(element)
    return () => {
      element.removeEventListener('scroll', scroll)
      state.attachScroller(null)
    }
  }, [state])
  return <div className="terminal lingnet-terminal-workspace">
    <div ref={scrollElement} className={view.loading ? 'messages loading-history' : 'messages'}>
      {view.loading && <TranscriptLoading />}
      <TranscriptRail scroller={scroller} signal={signal} />
      {view.loadingOlder && <div className="older">加载更早的消息…</div>}
      <LingnetTranscriptRows api={api} uiFeedback={uiFeedback} signal={signal} feedback={feedback} excerpts={excerpts} active
        blocks={view.blocks} openProcesses={view.openProcesses} turnEnds={view.turnEnds} turnModels={view.turnModels}
        turnExecutions={view.turnExecutions} running={view.busy} toggleProcess={state.toggleProcess} errorMessage={requestErrorMessage} />
      {view.busy && <div className="working">
        <span className="spinner" /><span className="progress">{view.workingText}</span>
        {control && <button className="stop" title="打断（同终端里按 Esc）" onClick={() => { if (isCurrent()) void state.stop() }}>停止</button>}
      </div>}
    </div>
    {control && view.waiting && <Suspense fallback={null}>
      <Approval screen={view.screen} revision={view.screenRevision} choice={view.choice}
        answer={key => { if (isCurrent()) state.answerChoice(id, key) }} />
    </Suspense>}
    {control && <footer className="composer" onDragOver={event => event.preventDefault()} onDrop={event => {
      event.preventDefault()
      if (isCurrent()) state.onDrop(event.nativeEvent)
    }}>
      <Suspense fallback={null}>
        <Queue key={id} ai="claude-code" session={id} api={api} signal={signal} items={view.outbox}
          paused={view.outboxPaused} canGuide={!view.waiting} plan={view.plan} auto={view.autoplan}
          errorMessage={requestErrorMessage} replace={items => { if (isCurrent()) state.setOutbox(items) }}
          changed={() => { if (isCurrent()) void state.pullOutbox() }}
          startPlan={() => { if (isCurrent()) void state.startPlan() }}
          dismissPlan={() => { if (isCurrent()) void state.dismissPlan() }}
          setAuto={on => { if (isCurrent()) void state.setAutoplan(on) }} addControl={ignore} />
      </Suspense>
      {view.localQueued.map(item => <div key={item.id} className="queued lingnet-queued-row">
        <div className="lingnet-queue-react-host">
          <Suspense fallback={null}>
            <QueuedMessage item={item} api={api} signal={signal} editable={item.phase !== 'submitting'} canEdit={false}
              canRetry={!!item.error} status={item.error ? '未能发送' : '本地待发送'} held
              statusTip={item.error || item.detail || '已保存到浏览器，连接恢复后提交'}
              remove={() => { if (isCurrent()) state.drop(item.id) }} retry={() => { if (isCurrent()) state.retryLocal(item.id) }}
              edit={ignore} save={ignore} keydown={ignore} change={ignore} guide={ignore} setFiles={ignore}
              filesBusy={ignore} startDrag={ignore} />
          </Suspense>
        </div>
      </div>)}
      <Suspense fallback={null}>
        <Composer bindings={state.composerBindings} images={view.composerImages} placeholder={view.placeholder} signal={signal} />
      </Suspense>
    </footer>}
  </div>
}
