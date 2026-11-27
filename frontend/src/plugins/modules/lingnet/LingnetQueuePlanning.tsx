import React, { useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import type { QueuePlan } from '@lingnet/api'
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
  const surface = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = surface.current
    if (!element) return
    const x = Math.max(4, Math.min(target.x, window.innerWidth - element.offsetWidth - 4))
    const y = Math.max(4, Math.min(target.y, window.innerHeight - element.offsetHeight - 4))
    element.style.left = `${x}px`
    element.style.top = `${y}px`
    element.focus({ preventScroll: true })
    const outside = (event: Event) => {
      if (event.target instanceof Node && !element.contains(event.target)) closeMenu()
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', outside, true)
    window.addEventListener('resize', closeMenu)
    window.addEventListener('blur', closeMenu)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('scroll', outside, true)
      window.removeEventListener('resize', closeMenu)
      window.removeEventListener('blur', closeMenu)
    }
  }, [closeMenu, target])

  function invoke(action?: () => void) {
    closeMenu()
    if (target.origin?.isConnected) target.origin.focus({ preventScroll: true })
    action?.()
  }

  const options = queuePlanOptions(movable, auto, plan?.state === 'running')
  const row = target.row
  const commands = row ? rowCommands[row.kind] : []
  return createPortal(<div ref={surface} className="lingnet-queue-menu" tabIndex={-1}
    onContextMenu={event => event.preventDefault()} onKeyDown={event => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        invoke()
        return
      }
      if (event.key === 'Tab') { closeMenu(); return }
      if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
      event.preventDefault()
      const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
      if (!buttons.length) return
      const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
        : current < 0 ? (event.key === 'ArrowUp' ? buttons.length - 1 : 0)
          : (current + buttons.length + (event.key === 'ArrowUp' ? -1 : 1)) % buttons.length
      buttons[next]?.focus({ preventScroll: true })
    }}>
    <ul role="menu" aria-label="队列操作">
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
    </ul>
  </div>, document.body)
}
