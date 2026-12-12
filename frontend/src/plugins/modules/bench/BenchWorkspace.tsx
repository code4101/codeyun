import React, { useEffect, useState, type ReactNode } from 'react'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import {
  fetchBenchCatalog, fetchBenchRuns, fetchBenchTask, saveBenchTaskInstruction, startBenchRun,
  type BenchCatalog, type BenchRunDraft,
} from './benchApi'
import { benchRunOutputHtml, benchRuns, benchTasks, type BenchRun, type BenchTask } from './benchData'
import { BenchRunEditor } from './BenchRunEditor'
import {
  BenchDeliveriesView, BenchMatrixView, BenchMissingView, BenchResultView, BenchReviewView,
  BenchRunsView, BenchTaskView,
} from './BenchPanels'
import '@/features/reader/readerTheme.css'
import './benchWorkspace.css'

const BENCH_TASK_KEY = 'codeyun.bench.task.v1'
const initialTask = benchTasks[0]

/** 单视图：同一时刻只显示文件、运行配置、结果或评审之一。 */
type BenchPane =
  | { kind: 'compose'; seed?: BenchRun }
  | { kind: 'run'; runId: string; from: 'compose' | 'matrix' | 'deliveries' | 'list' }
  | { kind: 'runs' }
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

/** 任务内部：Tool Panel 是题目、任务数据与运行入口，右侧一次只显示一个视图。 */
function BenchTaskPanel({ task, tasks, selectedTaskId, onSelectTask, catalog, runs, instruction,
  defaultInstruction, loadError, selectedRunId, pane, onPane, onSaveInstruction, onStartRun,
  onOpenRun }: {
  task: BenchTask
  tasks: readonly BenchTask[]
  selectedTaskId: string
  onSelectTask: (id: string) => void
  catalog?: BenchCatalog
  runs: readonly BenchRun[]
  instruction: string
  defaultInstruction: string
  loadError: string
  selectedRunId: string
  pane: BenchPane
  onPane: (pane: BenchPane) => void
  onSaveInstruction: (text: string) => Promise<void>
  onStartRun: (draft: BenchRunDraft) => Promise<BenchRun>
  onOpenRun: (id: string, from: 'list' | 'matrix' | 'deliveries') => void
}) {
  const taskRuns = runs.filter(run => run.taskId === task.id)

  let detail: ReactNode = null
  if (pane?.kind === 'compose') {
    detail = catalog
      ? <BenchRunEditor key={pane.seed?.id ?? `new:${task.id}`} catalog={catalog} taskId={task.id}
        seed={pane.seed} onCancel={() => onPane({ kind: 'runs' })}
        onRun={async draft => {
          const run = await onStartRun(draft)
          onPane({ kind: 'run', runId: run.id, from: 'list' })
        }} />
      : <BenchMissingView message={loadError || '正在读取 Harness 与供应目录…'} />
  } else if (pane?.kind === 'run') {
    const run = runs.find(item => item.id === pane.runId)
    const back = () => {
      if (pane.from === 'matrix') onPane({ kind: 'matrix' })
      else if (pane.from === 'deliveries') onPane({ kind: 'deliveries' })
      else if (pane.from === 'list') onPane({ kind: 'runs' })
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
  } else if (pane?.kind === 'runs') {
    detail = <BenchRunsView task={task} runs={runs}
      onOpenRun={id => onOpenRun(id, 'list')}
      onCompose={() => onPane({ kind: 'compose', seed: taskRuns[0] })} />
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

  return <BenchTaskView task={task} tasks={tasks} selectedTaskId={selectedTaskId}
    onSelectTask={onSelectTask} instruction={instruction}
    defaultInstruction={defaultInstruction} onSaveInstruction={onSaveInstruction}
    detail={detail} deliveriesActive={pane?.kind === 'deliveries'}
    runsActive={pane?.kind === 'runs'}
    onOpenDeliveries={() => onPane({ kind: 'deliveries' })}
    onOpenRuns={() => onPane({ kind: 'runs' })}
    onClearDetail={() => onPane(null)} />
}

/**
 * CodeYun Bench 工作台：顶部只有工具菜单；Tool Panel 选择题目与任务数据，运行清单在主区域用表格展示。
 * 每次运行直接记录 Harness、供应、模型和推理强度的快照，不再维护 Agent 目录。
 */
export default function BenchWorkspace() {
  const [selectedTaskId, setSelectedTaskId] = useState(restoredTaskId)
  const [catalog, setCatalog] = useState<BenchCatalog | undefined>()
  const [runs, setRuns] = useState<BenchRun[]>(benchRuns)
  const [instruction, setInstruction] = useState(initialTask.instruction)
  const [defaultInstruction, setDefaultInstruction] = useState(initialTask.instruction)
  const [loadError, setLoadError] = useState('')
  const [pane, setPane] = useState<BenchPane>(null)
  const [selectedRunId, setSelectedRunId] = useState('')

  useEffect(() => {
    let current = true
    void Promise.all([fetchBenchCatalog(), fetchBenchRuns()])
      .then(([nextCatalog, runRows]) => {
        if (!current) return
        setCatalog(nextCatalog)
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

  function selectTask(id: string) {
    if (id === selectedTaskId) setPane(null)
    else setSelectedTaskId(id)
  }

  async function saveInstruction(taskId: string, text: string) {
    const saved = await saveBenchTaskInstruction(taskId, text)
    setInstruction(saved.instruction)
  }

  function openRun(runId: string, from: 'list' | 'matrix' | 'deliveries') {
    const run = runs.find(item => item.id === runId)
    if (!run) return
    setSelectedRunId(run.id)
    setPane({ kind: 'run', runId: run.id, from })
  }

  async function startRun(draft: BenchRunDraft): Promise<BenchRun> {
    const created = await startBenchRun(draft)
    const row = normalizeRun(created)
    setRuns(current => [row, ...current.filter(item => item.id !== row.id)])
    setSelectedRunId(row.id)
    return row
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
      <span className="bench-tool-name">CodeYun Bench</span>
    </div>
    <div className="bench-main">
      {selectedTask
        ? <BenchTaskPanel key={selectedTask.id} task={selectedTask} tasks={benchTasks}
          selectedTaskId={selectedTaskId} onSelectTask={selectTask}
          catalog={catalog} runs={runs} instruction={instruction}
          defaultInstruction={defaultInstruction} loadError={loadError}
          selectedRunId={selectedRunId} pane={pane} onPane={setPane}
          onSaveInstruction={text => saveInstruction(selectedTask.id, text)}
          onStartRun={startRun} onOpenRun={openRun} />
        : <BenchMissingView message="任务不存在或已被移除。" />}
    </div>
  </main>
}
