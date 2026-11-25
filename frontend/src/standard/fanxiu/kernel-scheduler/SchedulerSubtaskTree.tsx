import React, { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import type { FanxiuSubtaskNode, FanxiuSubtaskTreeResponse } from '@/api/fanxiu/scheduler'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { subtaskLeafCount, subtaskStatusLabel, subtaskTime } from './subtaskPresentation'

const settled = new Set(['completed', 'retained', 'settled', 'expired', 'unavailable', 'not_applicable', 'superseded'])
const groupStatus = new Set(['error', 'blocked', 'pending_validation'])

function timeText(value?: string | null) {
  return value ? value.replace('T', ' ').replace(/([+-]\d{2}:\d{2}|Z)$/, '') : '—'
}

export function SchedulerSubtaskTree({ tree, loading, error, refresh, openLogs }: {
  tree?: FanxiuSubtaskTreeResponse
  loading: boolean
  error?: string
  refresh: () => void
  openLogs: (node: FanxiuSubtaskNode) => void
}) {
  const [expansion, setExpansion] = useState<Record<string, boolean>>({})
  const [selectedId, setSelectedId] = useState('')
  const rows: { node: FanxiuSubtaskNode; depth: number; expanded: boolean }[] = []
  let selected: FanxiuSubtaskNode | undefined

  function visit(nodes: FanxiuSubtaskNode[], depth: number, visible: boolean) {
    for (const node of nodes) {
      const expanded = expansion[node.id] ?? !settled.has(node.status)
      if (node.id === selectedId) selected = node
      if (visible) rows.push({ node, depth, expanded })
      visit(node.children, depth + 1, visible && expanded)
    }
  }
  visit(tree?.nodes ?? [], 0, true)

  return <>
    {(error || !tree && loading) && <tr className="tree-feedback"><td colSpan={3}>
      <span className={error ? 'tree-error' : undefined} role={error ? 'alert' : 'status'}>{error || '正在读取子任务…'}</span>
      {error && <button type="button" disabled={loading} onClick={refresh}>重试</button>}
    </td></tr>}
    {rows.map(({ node, depth, expanded }) => {
      const leaf = node.kind === 'subtask'
      const instance = node.kind === 'instance'
        ? node.message.split('；')[0].replace(/ \d{2}:\d{2}/g, '').replace(' — ', '–') : ''
      return <tr key={node.id} className={`subtask-row ${leaf ? '' : 'is-group'} ${leaf && node.status === 'running' ? 'is-running-leaf' : ''}`}>
        <td className="subtask-name-cell" style={{ '--tree-depth': depth } as CSSProperties}>
          <div className="tree-name">
            {node.children.length > 0 ? <button type="button" className="tree-toggle" aria-expanded={expanded}
              aria-label={`${expanded ? '折叠' : '展开'}${node.label}`} onClick={() => setExpansion(previous => ({ ...previous, [node.id]: !expanded }))}>
              <span aria-hidden="true">{expanded ? '⌄' : '›'}</span>
            </button> : <span className="tree-spacer" />}
            <button type="button" className="node-name" onClick={() => setSelectedId(node.id)}>{node.label}</button>
            {!leaf && <span className="node-count">{subtaskLeafCount(node.children)} 项</span>}
            {instance && <span className="instance-note" title={node.message}>{instance}</span>}
          </div>
        </td>
        <td>{(leaf || groupStatus.has(node.status)) && <button type="button" className={`node-status status-${node.status}`}
          title={node.message || subtaskStatusLabel(node.status)} onClick={() => leaf ? openLogs(node) : setSelectedId(node.id)}>
          {node.status === 'running' && <span className="live-dot" aria-hidden="true" />}
          {node.status === 'completed' && <span className="complete-mark" aria-hidden="true">✓</span>}
          {subtaskStatusLabel(node.status)}
        </button>}</td>
        <td className="subtask-time" title={timeText(node.retry_at || node.due_at)}>
          {leaf ? subtaskTime(node.retry_at || node.due_at, tree?.business_date) : ''}
        </td>
      </tr>
    })}
    {selected && createPortal(<SubtaskDetails node={selected} capturedAt={tree?.fact_captured_at} loading={loading}
      refresh={refresh} close={() => setSelectedId('')} openLogs={openLogs} />, document.body)}
  </>
}

function SubtaskDetails({ node, capturedAt, loading, refresh, close, openLogs }: {
  node: FanxiuSubtaskNode
  capturedAt?: string | null
  loading: boolean
  refresh: () => void
  close: () => void
  openLogs: (node: FanxiuSubtaskNode) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  const timestamps = [
    ['计划触发', node.due_at], ['下次重试', node.retry_at], ['截止时间', node.deadline_at], ['完成时间', node.completed_at],
  ]
  return <dialog ref={dialog} className="scheduler-subtask-details" aria-label={node.label} onClose={close}>
    <header><h2>{node.label}</h2><button type="button" onClick={close}>关闭</button></header>
    <CatalogViewport label="子任务详情" className="scheduler-subtask-detail-body">
      <dl className="node-details">
        <dt>业务状态</dt><dd>{subtaskStatusLabel(node.status)}</dd>
        {node.cycle_key && <><dt>业务周期</dt><dd>{node.cycle_key}</dd></>}
        {timestamps.map(([label, value]) => value && <React.Fragment key={label}><dt>{label}</dt><dd>{timeText(value)}</dd></React.Fragment>)}
        <dt>说明</dt><dd>{node.message || '—'}</dd>
        {node.kind !== 'subtask' && <><dt>子任务数量</dt><dd>{subtaskLeafCount(node.children)} 项</dd></>}
        {capturedAt && <><dt>事实采集</dt><dd>{timeText(capturedAt)}</dd></>}
      </dl>
    </CatalogViewport>
    <footer>
      {node.kind === 'subtask' && <button type="button" onClick={() => openLogs(node)}>查看子任务日志</button>}
      <button type="button" disabled={loading} onClick={refresh}>刷新</button>
    </footer>
  </dialog>
}
