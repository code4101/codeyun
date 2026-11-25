import React from 'react'
import type { FanxiuKernelSchedulerTaskItem, FanxiuSubtaskNode, FanxiuSubtaskTreeResponse } from '@/api/fanxiu/scheduler'
import { SchedulerSubtaskTree } from './SchedulerSubtaskTree'
import { subtaskLeafCount } from './subtaskPresentation'
import './schedulerJobRows.css'

type Job = FanxiuKernelSchedulerTaskItem
type JobRow = { task?: Job; dailyGroup?: boolean; nested?: boolean }
type JobText = { nameHint: string; level: string; status: string; statusText: string; next: string; nextHint: string }

export interface SchedulerJobRowsProps {
  rows: JobRow[]
  daily: { count: number; running: boolean; expanded: boolean; next: string; nextHint: string }
  expandedTasks: ReadonlySet<string>
  trees: Record<string, FanxiuSubtaskTreeResponse | undefined>
  loading: Record<string, boolean>
  errors: Record<string, string | undefined>
  describe: (task: Job) => JobText
  toggleDaily: () => void
  toggleTask: (taskId: string) => void
  inspect: (taskId: string) => void
  openMenu: (event: MouseEvent, task: Job) => void
  openLogs: (task: Job) => void
  openSubtaskLogs: (node: FanxiuSubtaskNode) => void
  refresh: (taskId: string) => void
}

export function SchedulerJobRows({ rows, daily, expandedTasks, trees, loading, errors, describe, toggleDaily,
  toggleTask, inspect, openMenu, openLogs, openSubtaskLogs, refresh }: SchedulerJobRowsProps) {
  if (!rows.length) return <tr><td colSpan={3} className="empty-cell">暂无作业</td></tr>
  return <>{rows.map(({ task, dailyGroup, nested }) => {
    if (dailyGroup) return <tr key="daily-group" className="daily-group-row">
      <td><div className="job-name-line">
        <button type="button" className="aggregate-toggle" aria-expanded={daily.expanded} aria-label="展开或折叠日常集"
          onClick={toggleDaily}><span aria-hidden="true">{daily.expanded ? '⌄' : '›'}</span></button>
        <button type="button" className="job-name" onClick={toggleDaily}>日常集</button>
        <span className="daily-count">{daily.count} 项</span>
      </div></td>
      <td>{daily.running && <span className="job-status status-running">运行中</span>}</td>
      <td title={daily.nextHint}>{daily.next || '—'}</td>
    </tr>
    if (!task) return null
    const text = describe(task)
    const expanded = expandedTasks.has(task.id)
    const tree = trees[task.id]
    return <React.Fragment key={task.id}>
      <tr className={`scheduler-job-row ${text.level} ${nested ? 'daily-task-row' : ''}`} onContextMenu={event => {
        event.preventDefault()
        event.stopPropagation()
        openMenu(event.nativeEvent, task)
      }}>
        <td><div className="job-name-line">
          {task.aggregate ? <button type="button" className="aggregate-toggle" aria-expanded={expanded}
            aria-label={`${expanded ? '折叠' : '展开'}${task.label}`} onClick={() => toggleTask(task.id)}>
            <span aria-hidden="true">{expanded ? '⌄' : '›'}</span>
          </button> : <span className="aggregate-spacer" />}
          <button type="button" className="job-name" title={text.nameHint} onClick={() => inspect(task.id)}>{task.label}</button>
          {task.aggregate && tree && <span className="aggregate-summary">{subtaskLeafCount(tree.nodes)} 项</span>}
        </div></td>
        <td>{text.statusText && <button type="button" className={`job-status status-${text.status}`}
          title={task.last_message || '查看作业日志'} onClick={() => openLogs(task)}>{text.statusText}</button>}</td>
        <td title={text.nextHint}><span className={`next-trigger-time ${text.level}`}>{text.next || '—'}</span></td>
      </tr>
      {expanded && <SchedulerSubtaskTree tree={tree} loading={Boolean(loading[task.id])} error={errors[task.id]}
        refresh={() => refresh(task.id)} openLogs={openSubtaskLogs} />}
    </React.Fragment>
  })}</>
}
