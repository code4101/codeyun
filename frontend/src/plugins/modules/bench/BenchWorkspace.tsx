import React, { useEffect, useState, type ReactNode } from 'react'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import {
  deleteBenchRun, fetchBenchCatalog, fetchBenchRuns, fetchBenchTask, fetchBenchTasks, saveBenchTaskInstruction,
  setBenchRunFavorite, startBenchRun,
  type BenchCatalog, type BenchRunDraft, type BenchTaskInfo, type BenchTaskSummary, type BenchTaskVersion,
} from './benchApi'
import { benchRunOutputHtml, benchRuns, benchTasks, type BenchRun, type BenchTask } from './benchData'
import {
  BenchMatrixView, BenchMissingView, BenchResultView, BenchReviewView,
  BenchRunsView, BenchTaskView, runFailureReason,
} from './BenchPanels'
import { BenchVersionsView } from './BenchVersionsView'
import {
  benchRunHref, readBenchRunLink, readBenchTaskView, writeBenchTaskView,
  type BenchPaneState as BenchPane, type BenchRunSource,
} from './benchViewState'
import '@/features/reader/readerTheme.css'
import './benchWorkspace.css'

const BENCH_TASK_KEY = 'codeyun.bench.task.v1'
const initialTask = benchTasks[0]

function normalizeRun(row: Record<string, unknown>): BenchRun {
  const check = row.check as { passed?: unknown; output?: unknown } | undefined
  return {
    id: String(row.id),
    taskId: String(row.taskId ?? initialTask.id),
    taskVersion: row.taskVersion ? String(row.taskVersion) : undefined,
    taskVersionNumber: Number(row.taskVersionNumber ?? 0),
    taskCommit: row.taskCommit ? String(row.taskCommit) : undefined,
    taskTree: row.taskTree ? String(row.taskTree) : undefined,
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
    favorite: row.favorite === true,
    outputUrl: String(row.outputUrl ?? ''),
    notes: String(row.notes ?? ''),
    check: check ? { passed: check.passed === true, output: String(check.output ?? '') } : undefined,
  }
}

function savedTaskId(): string {
  try {
    return localStorage.getItem(BENCH_TASK_KEY) ?? ''
  } catch {
    return ''
  }
}

function resolveTaskSelection(tasks: readonly BenchTask[], currentId: string): string {
  if (tasks.some(task => task.id === currentId)) return currentId
  return tasks[0]?.id ?? initialTask.id
}

function benchTaskList(rows: readonly BenchTaskSummary[]): BenchTask[] {
  const fallback = new Map(benchTasks.map(task => [task.id, task]))
  return rows.map(row => {
    const local = fallback.get(row.id)
    return {
      id: row.id,
      title: row.title || local?.title || row.id,
      instruction: local?.instruction ?? '',
    }
  })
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
function BenchTaskPanel({ task, tasks, versions, selectedTaskId, onSelectTask, catalog, runs, instruction,
  defaultInstruction, version, loadError, selectedRunId, pane, onPane, onSaveInstruction,
  onStartRun, onDeleteRun, onSetFavorite, runsReady, runHref,
  onOpenRun }: {
  task: BenchTask
  tasks: readonly BenchTask[]
  versions: Record<string, BenchTaskVersion>
  selectedTaskId: string
  onSelectTask: (id: string) => void
  catalog?: BenchCatalog
  runs: readonly BenchRun[]
  instruction: string
  defaultInstruction: string
  version?: BenchTaskVersion
  loadError: string
  selectedRunId: string
  pane: BenchPane
  onPane: (pane: BenchPane) => void
  onSaveInstruction: (text: string) => Promise<void>
  onStartRun: (draft: BenchRunDraft) => Promise<BenchRun>
  onDeleteRun: (id: string, confirmed: boolean) => Promise<void>
  onSetFavorite: (id: string, favorite: boolean) => Promise<void>
  runsReady: boolean
  runHref: (taskId: string, runId: string, from: BenchRunSource) => string
  onOpenRun: (id: string, from: 'list' | 'matrix') => void
}) {
  let detail: ReactNode = null
  if (pane?.kind === 'run') {
    const run = runs.find(item => item.id === pane.runId)
    const back = () => onPane(pane.from === 'matrix' ? { kind: 'matrix' } : { kind: 'runs' })
    if (!run) {
      detail = <BenchPaneBack onBack={back}>
        {runsReady
          ? <BenchMissingView message="运行结果不存在或缺少可预览产物。" />
          : <BenchMissingView title="加载中" message="正在读取运行结果。" />}
      </BenchPaneBack>
    } else {
      const html = benchRunOutputHtml[run.id]
      const src = run.outputUrl.startsWith('/') ? run.outputUrl : undefined
      detail = html || src
        ? <BenchResultView run={run} task={tasks.find(item => item.id === run.taskId)}
          html={html} src={src} onBack={back} />
        : <BenchPaneBack onBack={back}>
          <BenchMissingView
            title={run.status === 'failed' ? '运行失败' : undefined}
            message={run.status === 'running'
              ? '运行尚未完成。'
              : runFailureReason(run) || '这次运行没有可预览产物。'} />
        </BenchPaneBack>
    }
  } else if (pane?.kind === 'runs') {
    detail = <BenchRunsView task={task} runs={runs} catalog={catalog} version={version}
      loadError={loadError} runHref={id => runHref(task.id, id, 'list')}
      onStartRun={onStartRun} onDeleteRun={onDeleteRun} onSetFavorite={onSetFavorite}
      onOpenRun={id => onOpenRun(id, 'list')} />
  } else if (pane?.kind === 'review') {
    detail = <BenchPaneBack onBack={() => onPane(null)}>
      <BenchReviewView task={task} runs={runs} selectedRun={runs.find(run => run.id === selectedRunId)} />
    </BenchPaneBack>
  } else if (pane?.kind === 'versions') {
    detail = <BenchPaneBack onBack={() => onPane(null)}>
      <BenchVersionsView task={task} />
    </BenchPaneBack>
  } else if (pane?.kind === 'matrix') {
    detail = <BenchPaneBack onBack={() => onPane(null)}>
      <BenchMatrixView runs={runs.filter(run => run.taskId === task.id)}
        runHref={run => runHref(run.taskId || task.id, run.id, 'matrix')}
        onOpenRun={id => onOpenRun(id, 'matrix')} onSetFavorite={onSetFavorite} />
    </BenchPaneBack>
  }

  return <BenchTaskView task={task} tasks={tasks} versions={versions} selectedTaskId={selectedTaskId}
    onSelectTask={onSelectTask} instruction={instruction}
    defaultInstruction={defaultInstruction} version={version} onSaveInstruction={onSaveInstruction}
    detail={detail}
    runsActive={pane?.kind === 'runs'}
    onOpenRuns={() => onPane({ kind: 'runs' })}
    onClearDetail={() => onPane(null)} />
}

/**
 * CodeYun Bench 工作台：顶部只有工具菜单；Tool Panel 选择题目与任务数据，运行清单在主区域用表格展示。
 * 每次运行直接记录 Harness、供应、模型和推理强度的快照，不再维护 Agent 目录。
 */
export default function BenchWorkspace({ route, navigation }: Pick<ReactRouteServices, 'route' | 'navigation'>) {
  const linkedRun = readBenchRunLink(route.query)
  const [tasks, setTasks] = useState<BenchTask[]>(benchTasks)
  const [tasksReady, setTasksReady] = useState(false)
  const [selectedTaskId, setSelectedTaskId] = useState(() => linkedRun?.taskId || savedTaskId() || initialTask.id)
  const [catalog, setCatalog] = useState<BenchCatalog | undefined>()
  const [runs, setRuns] = useState<BenchRun[]>(benchRuns)
  const [runsReady, setRunsReady] = useState(false)
  const [instruction, setInstruction] = useState(initialTask.instruction)
  const [defaultInstruction, setDefaultInstruction] = useState(initialTask.instruction)
  const [taskVersion, setTaskVersion] = useState<BenchTaskVersion>()
  const [taskVersions, setTaskVersions] = useState<Record<string, BenchTaskVersion>>({})
  const [loadError, setLoadError] = useState('')
  const [pane, setPane] = useState<BenchPane>(() => linkedRun
    ? { kind: 'run', runId: linkedRun.runId, from: linkedRun.from }
    : readBenchTaskView(selectedTaskId).pane ?? null)
  const [selectedRunId, setSelectedRunId] = useState(() => linkedRun?.runId
    || readBenchTaskView(selectedTaskId).selectedRunId || '')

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
      .finally(() => { if (current) setRunsReady(true) })
    // 首屏先显示静态兜底题；接口返回后以真实题目清单覆盖，并恢复已选题目。
    void fetchBenchTasks()
      .then(taskRows => {
        if (!current) return
        const nextTasks = benchTaskList(taskRows)
        setTasks(nextTasks)
        setTaskVersions(Object.fromEntries(taskRows.map(row => [row.id, row.version])))
        setSelectedTaskId(currentId => resolveTaskSelection(nextTasks, currentId))
      })
      .catch(() => {
        if (current) setSelectedTaskId(currentId => resolveTaskSelection(benchTasks, currentId))
      })
      .finally(() => { if (current) setTasksReady(true) })
    return () => { current = false }
  }, [])

  const linkedRunKey = linkedRun ? `${linkedRun.taskId}\u0000${linkedRun.runId}\u0000${linkedRun.from}` : ''
  useEffect(() => {
    if (!linkedRun) return
    if (linkedRun.taskId) setSelectedTaskId(linkedRun.taskId)
    setSelectedRunId(linkedRun.runId)
    setPane({ kind: 'run', runId: linkedRun.runId, from: linkedRun.from })
  }, [linkedRunKey])

  useEffect(() => {
    try { localStorage.setItem(BENCH_TASK_KEY, selectedTaskId) } catch { /* Selection is optional. */ }
  }, [selectedTaskId])

  useEffect(() => {
    writeBenchTaskView(selectedTaskId, { pane, selectedRunId })
  }, [selectedTaskId, pane, selectedRunId])

  useEffect(() => {
    const task = tasks.find(item => item.id === selectedTaskId)
    setInstruction(task?.instruction ?? '')
    setDefaultInstruction(task?.instruction ?? '')
    setTaskVersion(undefined)
    let current = true
    const applyVersion = (taskInfo: BenchTaskInfo) => {
      if (!current || !taskInfo?.version) return
      setTaskVersion(taskInfo.version)
      setTaskVersions(current => ({ ...current, [selectedTaskId]: taskInfo.version }))
    }
    const syncVersion = () => {
      void fetchBenchTask(selectedTaskId).then(applyVersion).catch(() => undefined)
    }
    void fetchBenchTask(selectedTaskId)
      .then(taskInfo => {
        if (!current) return
        if (taskInfo?.instruction) setInstruction(taskInfo.instruction)
        if (taskInfo?.defaultInstruction) setDefaultInstruction(taskInfo.defaultInstruction)
        applyVersion(taskInfo)
      })
      .catch((error: unknown) => {
        if (current) setLoadError(error instanceof Error ? error.message : '任务说明读取失败')
      })
    const onVisibility = () => { if (document.visibilityState === 'visible') syncVersion() }
    window.addEventListener('focus', syncVersion)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      current = false
      window.removeEventListener('focus', syncVersion)
      document.removeEventListener('visibilitychange', onVisibility)
    }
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

  const selectedTask = tasks.find(task => task.id === selectedTaskId)

  function runHref(taskId: string, runId: string, from: BenchRunSource): string {
    return navigation.resolve(benchRunHref(route.path, taskId, runId, from))
  }

  function selectTask(id: string) {
    if (id === selectedTaskId) {
      setPane(null)
      return
    }
    const saved = readBenchTaskView(id)
    setSelectedTaskId(id)
    setPane(saved.pane ?? null)
    setSelectedRunId(saved.selectedRunId ?? '')
  }

  async function saveInstruction(taskId: string, text: string) {
    const saved = await saveBenchTaskInstruction(taskId, text)
    setInstruction(saved.instruction)
    setDefaultInstruction(saved.defaultInstruction)
    setTaskVersion(saved.version)
    setTaskVersions(current => ({ ...current, [taskId]: saved.version }))
  }

  function openRun(runId: string, from: 'list' | 'matrix') {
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

  async function deleteRun(runId: string, confirmed: boolean) {
    await deleteBenchRun(runId, confirmed)
    setRuns(current => current.filter(run => run.id !== runId))
    setSelectedRunId(current => current === runId ? '' : current)
    setPane(current => current?.kind === 'run' && current.runId === runId
      ? (current.from === 'matrix' ? { kind: 'matrix' } : { kind: 'runs' })
      : current)
  }

  async function setFavorite(runId: string, favorite: boolean) {
    setRuns(current => current.map(run => run.id === runId ? { ...run, favorite } : run))
    try {
      const saved = await setBenchRunFavorite(runId, favorite)
      const confirmed = saved?.favorite === true
      if (confirmed !== favorite) {
        setRuns(current => current.map(run => run.id === runId ? { ...run, favorite: confirmed } : run))
      }
    } catch (error) {
      setRuns(current => current.map(run => run.id === runId ? { ...run, favorite: !favorite } : run))
      throw error
    }
  }

  const menuItems: WorkspaceMenuItem[] = [{ id: 'view', label: '视图', children: [
    { id: 'open-versions', label: '版本对比' },
    { id: 'open-review', label: '评审说明' },
    { id: 'open-matrix', label: '模型 × Harness' },
  ] }]

  function selectMenu(id: string) {
    if (id === 'open-versions') setPane({ kind: 'versions' })
    else if (id === 'open-review') setPane({ kind: 'review' })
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
        ? <BenchTaskPanel key={selectedTask.id} task={selectedTask} tasks={tasks} versions={taskVersions}
          selectedTaskId={selectedTaskId} onSelectTask={selectTask}
          catalog={catalog} runs={runs} instruction={instruction}
          defaultInstruction={defaultInstruction} version={taskVersion} loadError={loadError}
          selectedRunId={selectedRunId} pane={pane} onPane={setPane}
          runsReady={runsReady} runHref={runHref}
          onSaveInstruction={text => saveInstruction(selectedTask.id, text)}
          onStartRun={startRun} onDeleteRun={deleteRun} onSetFavorite={setFavorite} onOpenRun={openRun} />
        : tasksReady
          ? <BenchMissingView message="任务不存在或已被移除。" />
          : <BenchMissingView title="加载中" message="正在读取题目列表。" />}
    </div>
  </main>
}
