import React from 'react'
import { LingnetContextMenu } from './LingnetContextMenu'
import type { QueuePlan } from '@lingnet/apiClient'
import { queuePlanOptions, type QueueMenuTarget, type QueueRowCommand } from '@lingnet/chat/queuePlanOptions'
import './lingnetQueuePlanning.css'

interface QueuePlanningProps {
  plan?: QueuePlan | null
  auto: boolean
  movable: number
  readonly: boolean
  menu?: QueueMenuTarget | null
  recoveryText?: string
  recoveryAction?: string
  start(): void
  dismiss(): void
  setAuto(value: boolean): void
  resume(): void
  closeMenu(): void
  rowAction(command: QueueRowCommand, id: string): void
}

export default function LingnetQueuePlanning(props: QueuePlanningProps) {
  const { plan, auto, readonly, recoveryText, recoveryAction, resume } = props
  return <>
    {recoveryText && <div className="queue-paused">
      <span>{recoveryText}</span>
      {!readonly && recoveryAction && <button type="button" onClick={resume}>{recoveryAction}</button>}
    </div>}
    {plan && <PlanBanner plan={plan} auto={auto} readonly={readonly} dismiss={props.dismiss} />}
    {props.menu && !readonly && <QueueMenu {...props} target={props.menu} />}
  </>
}

function PlanBanner({ plan, auto, readonly, dismiss }: Pick<QueuePlanningProps, 'auto' | 'readonly' | 'dismiss'> & { plan: QueuePlan }) {
  const label = auto ? 'AI 调度' : 'AI 排程'
  return <div className={`plan ${plan.state}`}>
    {plan.state === 'running' ? <>
      <span className="spin" aria-hidden="true" />
      <span className="text">{label}中：正在分析 {plan.count} 条排队的消息，{auto ? '排好再发下一条' : '几分钟后自动重排'}</span>
    </> : <>
      <span className="label">{label}{plan.state === 'failed' && '失败'}</span>
      {plan.state === 'done'
        ? <span className="text" title={plan.summary}>{plan.summary || '已重排'}
          {!!plan.parallel?.length && `；另开 ${plan.parallel.length} 个会话并行：${plan.parallel.map(row => row.texts.join('、')).join('；')}`}
        </span>
        : <span className="text" title={plan.error}>{plan.error}（队列没动）</span>}
      {!readonly && <button type="button" className="close" title="收起" aria-label="收起" onClick={dismiss}>✕</button>}
    </>}
  </div>
}

const pauseAfter = ['pause-after', '在此后暂停'] as const
const modelAfter = ['model-after', '在此后切换当前模型'] as const
const rowCommands = {
  message: [['comment', '评论'], ['pause-before', '在此前暂停'], pauseAfter, modelAfter],
  control: [pauseAfter, modelAfter, ['remove-control', '删除控制项']],
} as const

function QueueMenu({ target, movable, plan, auto, start, setAuto, closeMenu, rowAction }:
  Pick<QueuePlanningProps, 'movable' | 'plan' | 'auto' | 'start' | 'setAuto' | 'closeMenu' | 'rowAction'> & { target: QueueMenuTarget }) {
  const options = queuePlanOptions(movable, auto, plan?.state === 'running')
  const row = target.row
  const commands = row ? rowCommands[row.kind] : []
  return <LingnetContextMenu target={target} label="队列操作" close={closeMenu}>{invoke => <>
      {row && commands.map(([command, label]) => <React.Fragment key={command}>
        {command === 'remove-control' && <li role="separator" />}
        <li role="none"><button type="button" role="menuitem" tabIndex={-1}
          onClick={() => invoke(() => rowAction(command, row.id))}>{label}</button></li>
      </React.Fragment>)}
      {!!commands.length && <li role="separator" />}
      <li role="none"><button type="button" role="menuitem" tabIndex={-1} title={options.start.title}
        disabled={options.start.disabled} onClick={() => invoke(start)}>{options.start.text}</button></li>
      <li role="none"><button type="button" role="menuitem" tabIndex={-1} title={options.auto.title}
        disabled={options.auto.disabled} onClick={() => invoke(() => setAuto(!auto))}>{options.auto.text}</button></li>
  </>}</LingnetContextMenu>
}
