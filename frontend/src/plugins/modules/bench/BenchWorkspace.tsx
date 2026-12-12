import React, { useEffect, useState, type ReactNode } from 'react'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import {
  createBenchAgent, deleteBenchAgent, fetchBenchAgents, fetchBenchCatalog, fetchBenchRuns,
  fetchBenchTask, saveBenchTaskInstruction, startBenchAgent, updateBenchAgent,
  type BenchAgent, type BenchAgentDraft, type BenchCatalog,
} from './benchApi'
import { benchRunOutputHtml, benchRuns, benchTasks, type BenchRun, type BenchTask } from './benchData'
import { BenchAgentEditor } from './BenchAgentEditor'
import {
  BenchDeliveriesView, BenchMatrixView, BenchMissingView, BenchResultView, BenchReviewView, BenchTaskView,
} from './BenchPanels'
import '@/features/reader/readerTheme.css'
import './benchWorkspace.css'

const BENCH_TASK_KEY = 'codeyun.bench.task.v1'
const initialTask = benchTasks[0]

/** 单视图：同一时刻只显示文件、Agent、结果或评审之一。 */
type BenchPane =
  | { kind: 'agent'; agentId: string; creating?: boolean }
  | { kind: 'run'; runId: string; from: 'agent' | 'matrix' | 'deliveries' }
  | { kind: 'deliveries' }
  | { kind: 'review' }
  | { kind: 'matrix' }
  | null

function normalizeRun(row: Record<string, unknown>): BenchRun {
  return {
    id: String(row.id),
    taskId: String(row.taskId ?? initialTask.id),
    harnessId: String(row.harnessId ?? ''),
    harnessLabel: row.harnessLabel ? String(row.harnessLabel) : undefined,
    harnessVersion: row.harnessVersion ? String(row.harnessVersion) : undefined,
    modelId: String(row.modelId ?? ''),
    modelLabel: row.modelLabel ? String(row.modelLabel) : undefined,
    resourceId: row.resourceId ? String(row.resourceId) : undefined,
    resourceLabel: row.resourceLabel ? String(row.resourceLabel) : undefined,
    agentId: row.agentId ? String(row.agentId) : undefined,
    agentName: row.agentName ? String(row.agentName) : undefined,
    effort: row.effort ? String(row.effort) : undefined,
    startedAt: String(row.startedAt ?? ''),
    durationMs: Number(row.durationMs ?? 0),
    status: row.status === 'success' ? 'success' : row.status === 'running' ? 'running' : 'failed',
    outputUrl: String(row.outputUrl ?? ''),
    notes: String(row.notes ?? ''),
  }
}

function agentName(agent: { name?: string; displayName?: string }): string {
  return (agent.displayName || agent.name || '').trim() || 'Agent'
}

function restoredTaskId(): string {
  try {
    const saved = localStorage.getItem(BENCH_TASK_KEY)
    if (saved && benchTasks.some(task => task.id === saved)) return saved
  } catch { /* Default task is fine. */ }
  return initialTask.id
}

function BenchPaneBack({ onBack, children }: { onBack: () => void; children: ReactNode }) {
  return <div className="bench-detail-stack">
    <div className="bench-pane-nav">
      <button type="button" className="bench-back" onClick={onBack}>← 返回</button>
    </div>
    {children}
  </div>
}

/** 任务内部：左侧固定为文件树与 Agents，右侧一次只显示一个视图。 */
function BenchTaskPanel({ task, agents, catalog, runs, instruction, defaultInstruction, loadError,
  selectedRunId, pane, onPane, onSaveInstruction, onSaveAgent, onRunAgent, onDeleteAgent, onOpenRun }: {
  task: BenchTask
  agents: readonly BenchAgent[]
  catalog?: BenchCatalog
  runs: readonly BenchRun[]
  instruction: string
  defaultInstruction: string
  loadError: string
  selectedRunId: string
  pane: BenchPane
  onPane: (pane: BenchPane) => void
  onSaveInstruction: (text: string) => Promise<void>
  onSaveAgent: (draft: BenchAgentDraft, current?: BenchAgent) => Promise<BenchAgent>
  onRunAgent: (agent: BenchAgent) => Promise<void>
  onDeleteAgent: (agent: BenchAgent) => Promise<void>
  onOpenRun: (id: string, from: 'agent' | 'matrix' | 'deliveries') => void
}) {
  const taskAgents = agents.filter(agent => agent.taskId === task.id)
  const selectedAgent = pane?.kind === 'agent' && !pane.creating
    ? taskAgents.find(agent => agent.id === pane.agentId)
    : undefined
  const otherNames = taskAgents.filter(agent => agent.id !== selectedAgent?.id).map(agentName)
  const agentRuns = selectedAgent ? runs.filter(run => run.agentId === selectedAgent.id) : []

  let detail: ReactNode = null
  if (pane?.kind === 'agent') {
    detail = catalog
      ? <BenchAgentEditor key={pane.creating ? `new:${task.id}` : pane.agentId || `new:${task.id}`}
        agent={selectedAgent} catalog={catalog} taskId={task.id} otherNames={otherNames} runs={agentRuns}
        onOpenRun={id => onOpenRun(id, 'agent')}
        onSave={async (draft, current) => {
          const saved = await onSaveAgent(draft, current)
          onPane({ kind: 'agent', agentId: saved.id })
          return saved
        }}
        onRun={onRunAgent}
        onDelete={async agent => {
          await onDeleteAgent(agent)
          onPane(null)
        }} />
      : <BenchMissingView message={loadError || '正在读取 Harness 与供应目录…'} />
  } else if (pane?.kind === 'run') {
    const run = runs.find(item => item.id === pane.runId)
    const back = () => {
      if (pane.from === 'matrix') onPane({ kind: 'matrix' })
      else if (pane.from === 'deliveries') onPane({ kind: 'deliveries' })
      else if (run?.agentId) onPane({ kind: 'agent', agentId: run.agentId })
      else onPane(null)
    }
    if (!run) {
      detail = <BenchPaneBack onBack={back}><BenchMissingView message="运行结果不存在或缺少可预览产物。" /></BenchPaneBack>
    } else {
      const html = benchRunOutputHtml[run.id]
      const src = run.outputUrl.startsWith('/') ? run.outputUrl : undefined
      detail = html || src
        ? <BenchResultView run={run} task={benchTasks.find(item => item.id === run.taskId)}
          html={html} src={src} onBack={back} />
        : <BenchPaneBack onBack={back}>
          <BenchMissingView message={run.status === 'running' ? '运行尚未完成。' : '这次运行没有可预览产物。'} />
        </BenchPaneBack>
    }
  } else if (pane?.kind === 'review') {
    detail = <BenchPaneBack onBack={() => onPane(null)}>
      <BenchReviewView task={task} runs={runs} selectedRun={runs.find(run => run.id === selectedRunId)} />
    </BenchPaneBack>
  } else if (pane?.kind === 'matrix') {
    detail = <BenchPaneBack onBack={() => onPane(null)}>
      <BenchMatrixView runs={runs} onOpenRun={id => onOpenRun(id, 'matrix')} />
    </BenchPaneBack>
  } else if (pane?.kind === 'deliveries') {
    detail = <BenchDeliveriesView task={task} runs={runs}
      onOpenRun={id => onOpenRun(id, 'deliveries')} />
  }

  return <BenchTaskView task={task} agents={agents} instruction={instruction}
    defaultInstruction={defaultInstruction} onSaveInstruction={onSaveInstruction}
    selectedAgentId={pane?.kind === 'agent' ? pane.agentId : ''} detail={detail}
    deliveriesActive={pane?.kind === 'deliveries'} onOpenDeliveries={() => onPane({ kind: 'deliveries' })}
    onSelectAgent={id => onPane({ kind: 'agent', agentId: id })}
    onClearAgent={() => onPane(null)}
    onCreateAgent={() => onPane({ kind: 'agent', agentId: '', creating: true })} />
}

/**
 * CodeYun Bench 工作台：顶部选择任务，下面左侧是任务包与 Agents，右侧单视图。
 * Agent 的 Harness、供应、模型和推理强度来自 Lingnet 的共享资源目录。
 */
export default function BenchWorkspace() {
  const [selectedTaskId, setSelectedTaskId] = useState(restoredTaskId)
  const [catalog, setCatalog] = useState<BenchCatalog | undefined>()
  const [agents, setAgents] = useState<BenchAgent[]>([])
  const [runs, setRuns] = useState<BenchRun[]>(benchRuns)
  const [instruction, setInstruction] = useState(initialTask.instruction)
  const [defaultInstruction, setDefaultInstruction] = useState(initialTask.instruction)
  const [loadError, setLoadError] = useState('')
  const [pane, setPane] = useState<BenchPane>(null)
  const [selectedRunId, setSelectedRunId] = useState('')

  useEffect(() => {
    let current = true
    void Promise.all([fetchBenchCatalog(), fetchBenchAgents(), fetchBenchRuns()])
      .then(([nextCatalog, nextAgents, runRows]) => {
        if (!current) return
        setCatalog(nextCatalog)
        setAgents(nextAgents)
        setRuns((Array.isArray(runRows) ? runRows : []).map((row: Record<string, unknown>) => normalizeRun(row)))
      })
      .catch((error: unknown) => {
        if (current) setLoadError(error instanceof Error ? error.message : '加载失败')
      })
    return () => { current = false }
  }, [])

  useEffect(() => {
    try { localStorage.setItem(BENCH_TASK_KEY, selectedTaskId) } catch { /* Selection is optional. */ }
  }, [selectedTaskId])

  useEffect(() => {
    const task = benchTasks.find(item => item.id === selectedTaskId)
    setInstruction(task?.instruction ?? '')
    setDefaultInstruction(task?.instruction ?? '')
    setPane(null)
    setSelectedRunId('')
    let current = true
    void fetchBenchTask(selectedTaskId)
      .then(taskInfo => {
        if (!current) return
        if (taskInfo?.instruction) setInstruction(taskInfo.instruction)
        if (taskInfo?.defaultInstruction) setDefaultInstruction(taskInfo.defaultInstruction)
      })
      .catch((error: unknown) => {
        if (current) setLoadError(error instanceof Error ? error.message : '任务说明读取失败')
      })
    return () => { current = false }
  }, [selectedTaskId])

  const hasRunning = runs.some(run => run.status === 'running')
  useEffect(() => {
    if (!hasRunning) return
    const timer = window.setInterval(() => {
      void fetchBenchRuns().then(rows => {
        if (Array.isArray(rows)) setRuns(rows.map((row: Record<string, unknown>) => normalizeRun(row)))
      }).catch(() => undefined)
    }, 8000)
    return () => window.clearInterval(timer)
  }, [hasRunning])

  const selectedTask = benchTasks.find(task => task.id === selectedTaskId)

  async function saveInstruction(taskId: string, text: string) {
    const saved = await saveBenchTaskInstruction(taskId, text)
    setInstruction(saved.instruction)
  }

  function openRun(runId: string, from: 'agent' | 'matrix' | 'deliveries') {
    const run = runs.find(item => item.id === runId)
    if (!run) return
    setSelectedRunId(run.id)
    setPane({ kind: 'run', runId: run.id, from })
  }

  async function saveAgent(draft: BenchAgentDraft, currentAgent?: BenchAgent): Promise<BenchAgent> {
    const saved = currentAgent
      ? await updateBenchAgent(currentAgent.id, draft)
      : await createBenchAgent(draft)
    setAgents(current => {
      const exists = current.some(agent => agent.id === saved.id)
      return exists ? current.map(agent => agent.id === saved.id ? saved : agent) : [...current, saved]
    })
    return saved
  }

  async function runAgent(agent: BenchAgent) {
    const created = await startBenchAgent(agent.id)
    const row = normalizeRun(created)
    setRuns(current => [row, ...current])
    setSelectedRunId(row.id)
  }

  async function removeAgent(agent: BenchAgent) {
    await deleteBenchAgent(agent.id)
    setAgents(current => current.filter(item => item.id !== agent.id))
  }

  const menuItems: WorkspaceMenuItem[] = [{ id: 'view', label: '视图', children: [
    { id: 'open-review', label: '评审说明' },
    { id: 'open-matrix', label: '组合矩阵' },
  ] }]

  function selectMenu(id: string) {
    if (id === 'open-review') setPane({ kind: 'review' })
    else if (id === 'open-matrix') setPane({ kind: 'matrix' })
  }

  return <main className="bench-workspace library-reader-theme-dialog is-reader-theme-standard">
    <div className="bench-topbar">
      <div className="bench-menu-host">
        <WorkspaceMenuView items={menuItems} onSelect={selectMenu} />
      </div>
      <nav className="bench-task-bar" aria-label="任务">
        {benchTasks.map(task => <button key={task.id} type="button" className="bench-task-chip"
          aria-current={task.id === selectedTaskId ? 'true' : undefined}
          onClick={() => setSelectedTaskId(task.id)}>{task.title}</button>)}
      </nav>
    </div>
    <div className="bench-main">
      {selectedTask
        ? <BenchTaskPanel key={selectedTask.id} task={selectedTask} agents={agents} catalog={catalog}
          runs={runs} instruction={instruction} defaultInstruction={defaultInstruction} loadError={loadError}
          selectedRunId={selectedRunId} pane={pane} onPane={setPane}
          onSaveInstruction={text => saveInstruction(selectedTask.id, text)}
          onSaveAgent={saveAgent} onRunAgent={runAgent} onDeleteAgent={removeAgent} onOpenRun={openRun} />
        : <BenchMissingView message="任务不存在或已被移除。" />}
    </div>
  </main>
}
