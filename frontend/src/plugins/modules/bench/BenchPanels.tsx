import React from 'react'
import type { BenchHarness, BenchModel, BenchRun, BenchTask } from './benchData'
import { benchHarnesses, benchModels, harnessById, modelById } from './benchData'

const taskStatusLabel: Record<BenchTask['status'], string> = {
  ready: '待运行',
  running: '运行中',
  done: '已完成',
}

const runStatusLabel: Record<BenchRun['status'], string> = {
  success: '成功',
  failed: '失败',
  running: '运行中',
}

export function formatDuration(ms: number): string {
  if (ms < 1000) return `${ms} ms`
  const seconds = Math.round(ms / 1000)
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`
}

function formatStartedAt(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

export function BenchTaskList({ tasks, selectedId, onSelect }: {
  tasks: readonly BenchTask[]
  selectedId: string
  onSelect: (id: string) => void
}) {
  return <div className="bench-list" aria-label="任务列表">
    <div className="bench-list-caption">共 {tasks.length} 个任务</div>
    {tasks.map(task => <button key={task.id} type="button" className="bench-list-item"
      aria-current={task.id === selectedId ? 'true' : undefined} onClick={() => onSelect(task.id)}>
      <span className="bench-list-row">
        <span className="bench-list-title">{task.title}</span>
        <span className={`bench-status is-${task.status}`}>{taskStatusLabel[task.status]}</span>
      </span>
      <span className="bench-list-meta">{task.modality} · {task.materials.length} 份材料</span>
    </button>)}
  </div>
}

export function BenchRunList({ runs, selectedId, onSelect }: {
  runs: readonly BenchRun[]
  selectedId: string
  onSelect: (id: string) => void
}) {
  return <div className="bench-list" aria-label="运行列表">
    <div className="bench-list-caption">共 {runs.length} 次运行</div>
    {runs.map(run => <button key={run.id} type="button" className="bench-list-item"
      aria-current={run.id === selectedId ? 'true' : undefined} onClick={() => onSelect(run.id)}>
      <span className="bench-list-row">
        <span className={`bench-status-dot is-${run.status}`} aria-hidden="true" />
        <span className="bench-list-title">{harnessById(run.harnessId)?.name ?? run.harnessId}</span>
        <span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span>
      </span>
      <span className="bench-list-meta">{modelById(run.modelId)?.name ?? run.modelId} · {formatDuration(run.durationMs)}</span>
    </button>)}
  </div>
}

export function BenchRunInfo({ run }: { run?: BenchRun }) {
  if (!run) return <div className="bench-info-empty">选择一个运行查看详情。</div>
  return <div className="bench-info">
    <dl>
      <dt>运行</dt><dd className="bench-mono">{run.id}</dd>
      <dt>状态</dt><dd><span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span></dd>
      <dt>Harness</dt><dd>{harnessById(run.harnessId)?.name ?? run.harnessId} <small className="bench-info-sub">{harnessById(run.harnessId)?.version}</small></dd>
      <dt>模型</dt><dd>{modelById(run.modelId)?.name ?? run.modelId} <small className="bench-info-sub">{modelById(run.modelId)?.provider}</small></dd>
      <dt>开始</dt><dd>{formatStartedAt(run.startedAt)}</dd>
      <dt>耗时</dt><dd>{formatDuration(run.durationMs)}</dd>
      <dt>输出</dt><dd className="bench-mono">{run.outputUrl}</dd>
    </dl>
    <section className="bench-info-section">
      <h3>备注</h3>
      <p className="bench-info-notes">{run.notes}</p>
    </section>
  </div>
}

export function BenchTaskView({ task, runs, onOpenRun }: {
  task: BenchTask
  runs: readonly BenchRun[]
  onOpenRun: (id: string) => void
}) {
  const taskRuns = runs.filter(run => run.taskId === task.id)
  return <div className="bench-doc-scroll">
    <article className="bench-doc">
      <header className="bench-doc-head">
        <div className="bench-kicker">{task.modality} · {task.id}</div>
        <h1>{task.title}</h1>
        <div className="bench-meta-row">
          <span className={`bench-status is-${task.status}`}>{taskStatusLabel[task.status]}</span>
          <span>{task.materials.length} 份材料</span>
          <span>{taskRuns.length} 次运行</span>
        </div>
      </header>
      <section>
        <h2>任务说明</h2>
        <p>{task.instruction}</p>
      </section>
      <section>
        <h2>材料</h2>
        <ul className="bench-materials">
          {task.materials.map(material => <li key={material.name}>
            <span className="bench-material-kind">{material.kind}</span>
            <span className="bench-material-body"><strong>{material.name}</strong><small>{material.note}</small></span>
          </li>)}
        </ul>
      </section>
      <section>
        <h2>运行记录</h2>
        {taskRuns.length ? <table className="bench-table">
          <thead><tr><th>运行</th><th>Harness</th><th>模型</th><th>耗时</th><th>状态</th></tr></thead>
          <tbody>{taskRuns.map(run => <tr key={run.id}>
            <td><button type="button" className="bench-link" onClick={() => onOpenRun(run.id)}>{run.id}</button></td>
            <td>{harnessById(run.harnessId)?.name ?? run.harnessId}</td>
            <td>{modelById(run.modelId)?.name ?? run.modelId}</td>
            <td>{formatDuration(run.durationMs)}</td>
            <td><span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span></td>
          </tr>)}</tbody>
        </table> : <p className="bench-muted">暂无运行记录。</p>}
      </section>
    </article>
  </div>
}


/** 组合视图：行是 harness，列是 model，单元格是该组合的运行。 */
export function BenchMatrixView({ runs, onOpenRun }: {
  runs: readonly BenchRun[]
  onOpenRun: (id: string) => void
}) {
  return <div className="bench-doc-scroll">
    <article className="bench-doc bench-matrix-doc">
      <header className="bench-doc-head">
        <div className="bench-kicker">组合矩阵</div>
        <h1>Harness × Model</h1>
        <p className="bench-muted">两条轴独立组合；单元格里是同一任务在该组合下的运行记录。</p>
      </header>
      <table className="bench-matrix">
        <thead><tr><th />{benchModels.map(model => <th key={model.id}>
          <span>{model.name}</span><small>{model.provider}</small>
        </th>)}</tr></thead>
        <tbody>{benchHarnesses.map(harness => <tr key={harness.id}>
          <th><span>{harness.name}</span><small>{harness.version} · {harness.transport}</small></th>
          {benchModels.map(model => {
            const cell = runs.filter(run => run.harnessId === harness.id && run.modelId === model.id)
            return <td key={model.id}>
              {cell.length ? cell.map(run => <button key={run.id} type="button" className="bench-matrix-run"
                title={`${run.id} · ${formatDuration(run.durationMs)}`} onClick={() => onOpenRun(run.id)}>
                <span className={`bench-status-dot is-${run.status}`} aria-hidden="true" />
                {formatDuration(run.durationMs)}
              </button>) : <span className="bench-matrix-empty">—</span>}
            </td>
          })}
        </tr>)}</tbody>
      </table>
      <section>
        <h2>说明</h2>
        <p className="bench-muted">同一次比较应固定任务、素材与预算，只替换其中一条轴；两条轴同时变化时无法判断差异来自哪一端。</p>
      </section>
    </article>
  </div>
}

export function BenchResultView({ run, task, html, src }: {
  run: BenchRun
  task?: BenchTask
  html?: string
  src?: string
}) {
  return <div className="bench-preview">
    <div className="bench-preview-bar">
      <span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span>
      <span>{task?.title ?? run.taskId}</span>
      <span className="bench-preview-meta">{harnessById(run.harnessId)?.name ?? run.harnessId} · {modelById(run.modelId)?.name ?? run.modelId} · {formatDuration(run.durationMs)}</span>
    </div>
    <iframe className="bench-preview-frame" title={`${run.id} 输出预览`} sandbox=""
      {...(src ? { src } : { srcDoc: html ?? '' })} />
  </div>
}

export function BenchReviewView({ task, runs, selectedRun }: {
  task?: BenchTask
  runs: readonly BenchRun[]
  selectedRun?: BenchRun
}) {
  const taskRuns = task ? runs.filter(run => run.taskId === task.id) : runs
  const success = taskRuns.find(run => run.status === 'success')
  const failed = taskRuns.find(run => run.status === 'failed')
  return <div className="bench-doc-scroll">
    <article className="bench-doc">
      <header className="bench-doc-head">
        <div className="bench-kicker">评审说明</div>
        <h1>{task?.title ?? '示例任务'}</h1>
        <p className="bench-muted">本地示例评审标准，用于验证 Bench 的阅读与对照流程。</p>
      </header>
      <section>
        <h2>检查项</h2>
        <ul className="bench-check-list">
          <li><span className="bench-check is-pass">通过</span><span>信息层级清晰，主视图、空状态与错误状态可区分。</span></li>
          <li><span className="bench-check is-pass">通过</span><span>无外部网络资源，预览可在离线环境打开。</span></li>
          <li><span className="bench-check is-pass">通过</span><span>窄屏下侧栏折叠后，主内容保持可读且无横向滚动。</span></li>
        </ul>
      </section>
      <section>
        <h2>运行对照</h2>
        {success && <div className="bench-review-run">
          <div><span className={`bench-status is-${success.status}`}>成功</span> <span className="bench-mono">{success.id}</span></div>
          <p>{success.notes}</p>
        </div>}
        {failed && <div className="bench-review-run">
          <div><span className={`bench-status is-${failed.status}`}>失败</span> <span className="bench-mono">{failed.id}</span></div>
          <p>{failed.notes}</p>
        </div>}
        {selectedRun && <p className="bench-muted">当前选中的运行：{selectedRun.id}（{runStatusLabel[selectedRun.status]}）</p>}
      </section>
    </article>
  </div>
}

export function BenchStartView({ title, description, task, run, onTask, onResult, onReview }: {
  title: string
  description: string
  task?: BenchTask
  run?: BenchRun
  onTask: () => void
  onResult: () => void
  onReview: () => void
}) {
  return <div className="bench-empty">
    <h2>{title}</h2>
    <p>{description}</p>
    <div className="bench-empty-actions">
      <button type="button" className="bench-action" disabled={!task} onClick={onTask}>任务详情</button>
      <button type="button" className="bench-action" disabled={!run} onClick={onResult}>结果预览</button>
      <button type="button" className="bench-action" onClick={onReview}>评审说明</button>
    </div>
  </div>
}

export function BenchMissingView({ message }: { message: string }) {
  return <div className="bench-empty"><h2>内容不可用</h2><p>{message}</p></div>
}
