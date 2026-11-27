import React, { lazy, memo, Suspense } from 'react'
import type { DisplayItem } from '@lingnet/chat/display'
import type { MessageExcerpts, MessageItemEvent, MessageItemPorts, MessageItemProps } from '@lingnet/chat/messageItemState'
import type { turnExecutionInfo } from '@lingnet/chat/replyExecution'
import type { Block, RunStep } from '@lingnet/chat/transcript'
import LingnetMessageItem from './LingnetMessageItem'
import { LingnetTranscriptProcess } from './LingnetTranscriptProcess'

const ExecutionStep = lazy(() => import('./LingnetExecutionStep'))
const TranscriptNavigation = lazy(() => import('./LingnetTranscriptNavigation'))
const HistoryLoading = lazy(() => import('./LingnetTranscriptChrome').then(module => ({ default: module.LingnetHistoryLoading })))

export function TranscriptRail({ scroller, signal }: { scroller?: HTMLElement; signal: AbortSignal }) {
  return <div className="prompt-rail lingnet-transcript-nav-host"><Suspense fallback={null}>
    {scroller && <TranscriptNavigation scroller={scroller} signal={signal} />}
  </Suspense></div>
}

export function TranscriptLoading() {
  return <div className="lingnet-history-loading-host"><Suspense fallback={null}><HistoryLoading /></Suspense></div>
}

interface TranscriptProps extends Pick<MessageItemPorts, 'api' | 'uiFeedback' | 'feedback' | 'errorMessage'> {
  signal: AbortSignal
  active: boolean
  excerpts: MessageExcerpts | null
  blocks: Block[]
  openProcesses: ReadonlySet<string>
  turnEnds: ReadonlySet<string>
  turnModels: ReadonlyMap<string, string>
  turnExecutions: ReturnType<typeof turnExecutionInfo>
  running: boolean
  messageOptions?: Pick<MessageItemProps, 'actions' | 'copyable' | 'copying'>
  onMessage?(item: DisplayItem, ...event: MessageItemEvent): void
  toggleProcess(key: string): void
}

/** Web chat, paper conversations and terminals use the same row keys and collapse behavior. */
export const LingnetTranscriptRows = memo(function LingnetTranscriptRows({ api, uiFeedback, signal, feedback, excerpts,
  active, blocks, openProcesses, turnEnds, turnModels, turnExecutions, running, messageOptions, onMessage, toggleProcess,
  errorMessage }: TranscriptProps) {
  function message(key: string, props: MessageItemProps) {
    return <div className="lingnet-message-host" key={key}>
      <LingnetMessageItem message={{ ...props, ...messageOptions }} api={api} uiFeedback={uiFeedback} feedback={feedback}
        excerpts={excerpts} active={active} signal={signal} errorMessage={errorMessage}
        emit={onMessage && ((...event) => onMessage(props.item, ...event))} />
    </div>
  }
  function execution(key: string, steps: RunStep[]) {
    return <div className="lingnet-execution-step-host" key={key}><Suspense fallback={null}>
      <ExecutionStep steps={steps} running={false} signal={signal} />
    </Suspense></div>
  }
  return <>{blocks.map(block => {
    if ('steps' in block) {
      const open = openProcesses.has(block.key)
      return <div key={block.key} className={open ? 'process lingnet-transcript-process open' : 'process lingnet-transcript-process'}>
        <LingnetTranscriptProcess label={block.label} open={open} toggle={() => { if (active && !signal.aborted) toggleProcess(block.key) }} />
        {open && <div className="process-body">{block.steps.map(step => 'steps' in step
          ? execution(step.key, step.steps) : message(step.key, { item: step.item }))}</div>}
      </div>
    }
    if ('run' in block) return execution(block.key, block.run)
    const key = block.item.key
    const details = turnExecutions.get(key)
    return message(block.key, { item: block.item, turnEnd: turnEnds.has(key), modelLabel: turnModels.get(key),
      executionLabel: details?.title, executionSummary: details?.label, running })
  })}</>
})
