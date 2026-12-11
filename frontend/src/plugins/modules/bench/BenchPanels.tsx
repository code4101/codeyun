import React, { useRef, useState } from 'react'
import { PlateEditor, type PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import type { BenchAgent, BenchCatalog } from './benchApi'
import type { BenchRun, BenchTask } from './benchData'
import { harnessById, modelById } from './benchData'

const modalityLabel: Record<BenchTask['modality'], string> = {
  ui: '界面设计',
  text: '文本处理',
  code: '代码工程',
}

/** Older run records store a CLI id; show the harness name users recognize. */
const harnessAlias: Record<string, string> = {
  'codex-cli': 'Codex CLI',
  'deepseek-cli': 'DeepSeek Harness',
}

const taskStatusLabel: Record<BenchTask['status'], string> = {
  ready: '可运行',
  running: '运行中',
  done: '已完成',
}

function taskStatus(task: BenchTask, runs: readonly BenchRun[]): BenchTask['status'] {
  const taskRuns = runs.filter(run => run.taskId === task.id)
  if (taskRuns.some(run => run.status === 'running')) return 'running'
  if (taskRuns.some(run => run.status === 'success')) return 'done'
  return task.status
}

const runStatusLabel: Record<BenchRun['status'], string> = {
  success: '成功',
  failed: '失败',
  running: '运行中',
}

const materialKindLabel: Record<BenchTask['materials'][number]['kind'], string> = {
  image: '图片',
  text: '文本',
  brief: '说明',
  pdf: 'PDF',
}

export function formatDuration(ms: number): string {
  if (!ms) return '—'
  if (ms < 1000) return `${ms} ms`
  const seconds = Math.round(ms / 1000)
  if (seconds < 60) return `${seconds} s`
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`
}

export function runHarnessLabel(run: BenchRun): string {
  const alias = harnessAlias[run.harnessLabel ?? '']
  return alias || run.harnessLabel || harnessById(run.harnessId)?.name || run.harnessId
}

export function runModelLabel(run: BenchRun): string {
  return run.modelLabel || modelById(run.modelId)?.name || run.modelId
}

function formatStartedAt(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

export function BenchTaskList({ tasks, agents, runs, selectedId, selectedAgentId, onSelect, onSelectAgent, onCreateAgent }: {
  tasks: readonly BenchTask[]
  agents: readonly BenchAgent[]
  runs: readonly BenchRun[]
  selectedId: string
  selectedAgentId: string
  onSelect: (id: string) => void
  onSelectAgent: (id: string) => void
  onCreateAgent: (taskId: string) => void
}) {
  return <div className="bench-list" aria-label="任务列表">
    <div className="bench-list-caption">共 {tasks.length} 个任务</div>
    {tasks.map(task => {
      const taskAgents = agents.filter(agent => agent.taskId === task.id)
      const active = task.id === selectedId
      return <div key={task.id} className="bench-task-group">
        <button type="button" className="bench-list-item"
          aria-current={active ? 'true' : undefined} onClick={() => onSelect(task.id)}>
          <span className="bench-list-row">
            <span className="bench-list-title">{task.title}</span>
            <span className={`bench-status is-${taskStatus(task, runs)}`}>{taskStatusLabel[taskStatus(task, runs)]}</span>
          </span>
          <span className="bench-list-meta">{modalityLabel[task.modality]} · {task.materials.length} 份材料</span>
        </button>
        {active && <div className="bench-subgroup" aria-label={`${task.title} 的 Agent`}>
          <div className="bench-subgroup-head">
            <span>Agents</span>
            <span className="bench-subgroup-count">{taskAgents.length}</span>
            <button type="button" className="bench-icon-button" title="为这个任务新建 Agent"
              aria-label="为这个任务新建 Agent" onClick={() => onCreateAgent(task.id)}>+</button>
          </div>
          {taskAgents.map(agent => <button key={agent.id} type="button" className="bench-subitem"
            aria-current={agent.id === selectedAgentId ? 'true' : undefined} onClick={() => onSelectAgent(agent.id)}>
            <span className="bench-subitem-title">{agent.name}</span>
            <span className="bench-subitem-meta">{agent.model}</span>
          </button>)}
          {!taskAgents.length && <p className="bench-subitem-empty">还没有 Agent。</p>}
        </div>}
      </div>
    })}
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
        <span className="bench-list-title">{runHarnessLabel(run)}</span>
        <span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span>
      </span>
      <span className="bench-list-meta">{runModelLabel(run)} · {formatDuration(run.durationMs)}</span>
    </button>)}
  </div>
}

export function BenchRunInfo({ run }: { run?: BenchRun }) {
  if (!run) return <div className="bench-info-empty">选择一个运行查看详情。</div>
  return <div className="bench-info">
    <dl>
      <dt>运行</dt><dd className="bench-mono">{run.id}</dd>
      <dt>状态</dt><dd><span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span></dd>
      <dt>Harness</dt><dd>{runHarnessLabel(run)} <small className="bench-info-sub">{run.harnessVersion || harnessById(run.harnessId)?.version}</small></dd>
      <dt>供应</dt><dd>{run.resourceLabel ?? run.resourceId ?? '—'}</dd>
      <dt>模型</dt><dd>{runModelLabel(run)} <small className="bench-info-sub">{run.effort || '默认推理强度'}</small></dd>
      {run.agentName && <><dt>Agent</dt><dd>{run.agentName}</dd></>}
      <dt>开始</dt><dd>{formatStartedAt(run.startedAt)}</dd>
      <dt>耗时</dt><dd>{formatDuration(run.durationMs)}</dd>
      <dt>输出</dt><dd className="bench-mono">{run.outputUrl || '—'}</dd>
    </dl>
    <section className="bench-info-section">
      <h3>备注</h3>
      <p className="bench-info-notes">{run.notes}</p>
    </section>
  </div>
}

export function BenchTaskView({ task, runs, agents, catalog, onOpenRun, onOpenAgent, onCreateAgent,
  instruction, onSaveInstruction }: {
  task: BenchTask
  runs: readonly BenchRun[]
  agents: readonly BenchAgent[]
  catalog?: BenchCatalog
  onOpenRun: (id: string) => void
  onOpenAgent: (id: string) => void
  onCreateAgent: (taskId: string) => void
  instruction: string
  onSaveInstruction: (text: string) => Promise<void>
}) {
  const taskRuns = runs.filter(run => run.taskId === task.id)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(instruction)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const editor = useRef<PlateEditorHandle>(null)

  async function saveInstruction() {
    const text = (editor.current?.snapshotMarkdown() ?? draft).trim()
    if (!text) {
      setError('任务说明不能为空。')
      return
    }
    setBusy(true)
    setError('')
    try {
      await onSaveInstruction(text)
      setEditing(false)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '保存失败，请重试。')
    } finally {
      setBusy(false)
    }
  }

  return <div className="bench-doc-scroll">
    <article className="bench-doc">
      <header className="bench-doc-head">
        <div className="bench-kicker">任务 · {modalityLabel[task.modality]}</div>
        <h1>{task.title}</h1>
        <div className="bench-meta-row">
          <span className={`bench-status is-${taskStatus(task, runs)}`}>{taskStatusLabel[taskStatus(task, runs)]}</span>
          <span>{task.materials.length} 份材料</span>
          <span>{taskRuns.length} 次运行</span>
        </div>
      </header>
      <section>
        <div className="bench-section-head">
          <h2>任务说明</h2>
          {!editing && <button type="button" className="bench-link"
            onClick={() => { setDraft(instruction); setError(''); setEditing(true) }}>编辑</button>}
        </div>
        {editing
          ? <form className="bench-instruction-form" onSubmit={event => { event.preventDefault(); void saveInstruction() }}>
            <div className="bench-instruction-editor">
              <PlateEditor ref={editor} modelValue={instruction} markdown readOnly={busy}
                onModelValueChange={setDraft} onSave={() => void saveInstruction()} />
            </div>
            {error && <p className="bench-form-message is-error" role="alert">{error}</p>}
            <div className="bench-form-actions">
              <button type="submit" className="bench-action is-primary" disabled={busy || !draft.trim()}>
                {busy ? '保存中…' : '保存说明'}
              </button>
              <button type="button" className="bench-action" disabled={busy}
                onClick={() => { setEditing(false); setError('') }}>取消</button>
              <span className="bench-form-note">保存后，新启动的运行都使用这段说明。</span>
            </div>
          </form>
          : <p className="bench-task-instruction">{instruction}</p>}
      </section>
      <section>
        <div className="bench-section-head">
          <h2>Agents</h2>
          <button type="button" className="bench-link" onClick={() => onCreateAgent(task.id)}>新建 Agent</button>
        </div>
        {agents.length ? <ul className="bench-agent-rows">
          {agents.map(agent => <li key={agent.id}>
            <button type="button" className="bench-agent-row" onClick={() => onOpenAgent(agent.id)}>
              <span className="bench-agent-row-name">{agent.name}</span>
              <span className="bench-agent-row-meta">
                {catalog?.harnesses.find(item => item.id === agent.harness)?.label ?? agent.harness}
                {' · '}{agent.model}{agent.effort ? ` · ${agent.effort}` : ''}
              </span>
            </button>
          </li>)}
        </ul> : <p className="bench-muted">还没有为这个任务配置 Agent。</p>}
      </section>
      <section>
        <h2>材料</h2>
        <ul className="bench-materials">
          {task.materials.map(material => <li key={material.name}>
            <span className="bench-material-kind">{materialKindLabel[material.kind]}</span>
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
            <td>{runHarnessLabel(run)}</td>
            <td>{runModelLabel(run)}</td>
            <td>{formatDuration(run.durationMs)}</td>
            <td><span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span></td>
          </tr>)}</tbody>
        </table> : <p className="bench-muted">暂无运行记录。</p>}
      </section>
    </article>
  </div>
}


/** 组合视图：行是 harness，列是已经出现过结果的 model。 */
export function BenchMatrixView({ runs, onOpenRun }: {
  runs: readonly BenchRun[]
  onOpenRun: (id: string) => void
}) {
  const harnesses = [...new Map(runs.map(run => [run.harnessId, {
    id: run.harnessId, label: runHarnessLabel(run),
  }])).values()]
  const models = [...new Map(runs.map(run => [run.modelLabel || run.modelId, {
    id: run.modelLabel || run.modelId, label: runModelLabel(run),
  }])).values()]
  return <div className="bench-doc-scroll">
    <article className="bench-doc bench-matrix-doc">
      <header className="bench-doc-head">
        <div className="bench-kicker">组合矩阵</div>
        <h1>Harness × Model</h1>
        <p className="bench-muted">两条轴独立组合；单元格里是同一任务在该组合下的运行记录。</p>
      </header>
      {runs.length === 0 ? <p className="bench-muted">还没有运行记录。</p> : <table className="bench-matrix">
        <thead><tr><th />{models.map(model => <th key={model.id}>
          <span>{model.label}</span>
        </th>)}</tr></thead>
        <tbody>{harnesses.map(harness => <tr key={harness.id}>
          <th><span>{harness.label}</span></th>
          {models.map(model => {
            const cell = runs.filter(run => run.harnessId === harness.id &&
              (run.modelLabel || run.modelId) === model.id)
            return <td key={model.id}>
              {cell.length ? cell.map(run => <button key={run.id} type="button" className="bench-matrix-run"
                title={`${run.id} · ${formatDuration(run.durationMs)}`} onClick={() => onOpenRun(run.id)}>
                <span className={`bench-status-dot is-${run.status}`} aria-hidden="true" />
                {formatDuration(run.durationMs)}
              </button>) : <span className="bench-matrix-empty">—</span>}
            </td>
          })}
        </tr>)}</tbody>
      </table>}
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
      <span className="bench-preview-meta">{runHarnessLabel(run)} · {run.resourceLabel ?? run.resourceId ?? ''} · {runModelLabel(run)} · {formatDuration(run.durationMs)}</span>
      {src && <a className="bench-preview-open" href={src} target="_blank" rel="noreferrer">新窗口打开</a>}
    </div>
    <iframe className="bench-preview-frame" title={`${run.id} 输出预览`}
      sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads"
      referrerPolicy="no-referrer"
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
        <h1>{task?.title ?? '评测任务'}</h1>
        <p className="bench-muted">同一任务、同一素材、同一预算下，只更换 harness 或 model；先看产物，再记录判断。</p>
      </header>
      <section>
        <h2>检查维度</h2>
        <ul className="bench-check-list">
          <li><span className="bench-check">结构</span><span>目录、章节、模式与附录能逐级到达；当前阅读位置可恢复，不靠记忆找路。</span></li>
          <li><span className="bench-check">检索</span><span>能从主题、模式名或正文找到目标；搜索、筛选或索引至少有一种足够快。</span></li>
          <li><span className="bench-check">阅读</span><span>正文有稳定的字号、行宽与段落节奏；图注、插图和正文不互相打断。</span></li>
          <li><span className="bench-check">视觉</span><span>层级来自排版而不是堆装饰；留白、颜色和边框克制且一致。</span></li>
          <li><span className="bench-check">适配</span><span>窄屏下导航可收起，正文不横向滚动；触控目标不拥挤。</span></li>
          <li><span className="bench-check">交付</span><span>入口为 index.html，无外部网络依赖；素材缺失或错误有可见说明。</span></li>
        </ul>
      </section>
      <section>
        <h2>运行对照</h2>
        {!taskRuns.length && <p className="bench-muted">还没有运行记录。完成后在左侧“运行”里选择一次结果。</p>}
        {success && <div className="bench-review-run">
          <div><span className={`bench-status is-${success.status}`}>成功</span> <span className="bench-mono">{success.id}</span></div>
          <p>{success.notes || '已完成，等待人工评审。'}</p>
        </div>}
        {failed && <div className="bench-review-run">
          <div><span className={`bench-status is-${failed.status}`}>失败</span> <span className="bench-mono">{failed.id}</span></div>
          <p>{failed.notes || '运行未完成，保留失败现场。'}</p>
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
