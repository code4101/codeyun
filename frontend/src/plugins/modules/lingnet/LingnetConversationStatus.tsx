import React from 'react'
import type { Goal } from '@lingnet/apiClient'
import '@lingnet/chat/conversationStatus.css'
import './lingnetConversationStatus.css'

export type GoalAction = 'pause' | 'resume' | 'clear'

export function LingnetGoalStatus({ goal, label, tip, tokens, running, readonly, busy, manage }: {
  goal: Goal; label: string; tip?: string; tokens?: string
  running: boolean; readonly: boolean; busy: boolean; manage(action: GoalAction): void
}) {
  const enabled = goal.status === 'active'
  return <div className={`goal ${goal.status}`} title={tip}>
    {readonly || goal.status === 'complete'
      ? <span className="goal-status">目标 · {label}</span>
      : <button type="button" className="goal-status goal-toggle" disabled={busy} aria-pressed={enabled}
        title={enabled ? '点击暂停自动续跑，不中断当前一轮' : '点击重新启用自动续跑'}
        onClick={() => manage(enabled ? 'pause' : 'resume')}>目标 · {label}</button>}
    {enabled && <span className="goal-used">{running ? '正在执行' : '当前空闲'}</span>}
    <span className="goal-text">{goal.objective}</span>
    {tokens && <span className="goal-used">{tokens} tokens</span>}
    {!readonly && <button type="button" className="goal-remove" disabled={busy} title="移除目标，保留会话记录"
      onClick={() => manage('clear')}>移除</button>}
  </div>
}

export function LingnetRunStatus({ showProgress, progress, readonly, stopping, stop }: {
  showProgress: boolean; progress?: string; readonly: boolean; stopping: boolean; stop(): void
}) {
  return <div className="working">
    {showProgress && <><span className="spinner" aria-hidden="true" /><span className="progress">{progress}</span></>}
    {!readonly && <button type="button" className="reply-stop" disabled={stopping} onClick={stop}>
      {stopping ? '正在停止…' : '停止'}
    </button>}
  </div>
}
