import React, { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import type { DockTool } from '@/components/docking/dockLayout'
import { EditorTabsView, type EditorTab } from '@/components/editor-workspace/EditorTabsView'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import {
  createBenchAgent, deleteBenchAgent, fetchBenchAgents, fetchBenchCatalog, fetchBenchRuns,
  fetchBenchTask, saveBenchTaskInstruction, startBenchAgent, updateBenchAgent,
  type BenchAgent, type BenchAgentDraft, type BenchCatalog,
} from './benchApi'
import { benchRunOutputHtml, benchRuns, benchTasks, type BenchRun } from './benchData'
import { BenchAgentEditor } from './BenchAgentEditor'
import {
  BenchMatrixView, BenchMissingView, BenchResultView, BenchReviewView, BenchRunInfo, BenchRunList,
  BenchStartView, BenchTaskList, BenchTaskView,
} from './BenchPanels'
import '@/features/reader/readerTheme.css'
import './benchWorkspace.css'

type BenchTabKind = 'empty' | 'task' | 'result' | 'review' | 'matrix' | 'agent'

interface BenchViewTab extends EditorTab {
  kind: BenchTabKind
  taskId?: string
  runId?: string
  agentId?: string
}

const benchDockTools: DockTool[] = [
  { id: 'tasks', title: '任务', icon: 'todo', position: 'left', open: true },
  { id: 'runs', title: '运行', icon: 'instructions', position: 'left', open: true },
  { id: 'run-info', title: '运行信息', icon: 'info', position: 'right', open: true },
]

const initialTask = benchTasks[0]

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

function baseTabs(): BenchViewTab[] {
  return [
    { id: 'agent:new:0', kind: 'agent', agentId: 'new', title: 'Agent 配置' },
    { id: `task:${initialTask.id}`, kind: 'task', taskId: initialTask.id, title: '任务详情' },
  ]
}

/**
 * CodeYun Bench 工作台：左侧 Agent / 任务 / 运行，中央多标签，右侧运行信息。
 * Agent 的 Harness、供应、模型和推理强度来自 Lingnet 的共享资源目录。
 */
export default function BenchWorkspace() {
  const [catalog, setCatalog] = useState<BenchCatalog | undefined>()
  const [agents, setAgents] = useState<BenchAgent[]>([])
  const [runs, setRuns] = useState<BenchRun[]>(benchRuns)
  const [instruction, setInstruction] = useState(initialTask.instruction)
  const [loadError, setLoadError] = useState('')
  const [dock] = useState(() => createWorkbenchDockState(null, benchDockTools))
  const dockState = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  const [tabs, setTabs] = useState<BenchViewTab[]>(baseTabs)
  const [activeTab, setActiveTab] = useState('agent:new:0')
  const [selectedTaskId, setSelectedTaskId] = useState(initialTask.id)
  const [selectedRunId, setSelectedRunId] = useState('')
  const [selectedAgentId, setSelectedAgentId] = useState('new')
  const sequence = useRef(0)

  useEffect(() => {
    let current = true
    void Promise.all([fetchBenchCatalog(), fetchBenchAgents(), fetchBenchRuns(), fetchBenchTask(initialTask.id)])
      .then(([nextCatalog, nextAgents, runRows, taskInfo]) => {
        if (!current) return
        setCatalog(nextCatalog)
        if (taskInfo?.instruction) setInstruction(taskInfo.instruction)
        setAgents(nextAgents)
        const loadedRuns = (Array.isArray(runRows) ? runRows : []).map((row: Record<string, unknown>) => normalizeRun(row))
        setRuns(loadedRuns)
        if (loadedRuns[0]) setSelectedRunId(loadedRuns[0].id)
        if (nextAgents[0]) {
          setSelectedAgentId(nextAgents[0].id)
          const id = `agent:${nextAgents[0].id}`
          setTabs(currentTabs => currentTabs.map(tab => tab.id === 'agent:new:0'
            ? { id, kind: 'agent', agentId: nextAgents[0].id, title: `Agent · ${nextAgents[0].name}` }
            : tab))
          setActiveTab(current => current === 'agent:new:0' ? id : current)
        }
      })
      .catch((error: unknown) => {
        if (current) setLoadError(error instanceof Error ? error.message : '加载失败')
      })
    return () => { current = false }
  }, [])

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
  const selectedRun = runs.find(run => run.id === selectedRunId)
  const currentTab = tabs.find(tab => tab.id === activeTab)

  function newTab() {
    const id = `empty:${++sequence.current}`
    setTabs(current => [...current, { id, kind: 'empty', title: '新标签页' }])
    setActiveTab(id)
  }

  async function saveInstruction(taskId: string, text: string) {
    const saved = await saveBenchTaskInstruction(taskId, text)
    setInstruction(saved.instruction)
  }

  function openTask(taskId: string) {
    const task = benchTasks.find(item => item.id === taskId)
    if (!task) return
    const id = `task:${task.id}`
    setSelectedTaskId(task.id)
    setTabs(current => current.some(tab => tab.id === id)
      ? current
      : [...current, { id, kind: 'task', taskId: task.id, title: `任务 · ${task.title}` }])
    setActiveTab(id)
  }

  function openAgent(agentId: string) {
    const agent = agents.find(item => item.id === agentId)
    if (!agent) return
    const id = `agent:${agent.id}`
    setSelectedAgentId(agent.id)
    setSelectedTaskId(agent.taskId)
    setTabs(current => current.some(tab => tab.id === id)
      ? current
      : [...current, { id, kind: 'agent', agentId: agent.id, title: `Agent · ${agent.name}` }])
    setActiveTab(id)
  }

  function openNewAgent(taskId = selectedTaskId) {
    const id = `agent:new:${++sequence.current}`
    setSelectedTaskId(taskId)
    setSelectedAgentId('new')
    setTabs(current => [...current, { id, kind: 'agent', agentId: 'new', title: 'Agent 配置' }])
    setActiveTab(id)
  }

  function openResult(runId: string) {
    const run = runs.find(item => item.id === runId)
    if (!run) return
    const id = `result:${run.id}`
    setSelectedRunId(run.id)
    setSelectedTaskId(run.taskId)
    setTabs(current => current.some(tab => tab.id === id)
      ? current
      : [...current, { id, kind: 'result', runId: run.id, title: `结果 · ${run.harnessLabel ?? run.harnessId}` }])
    setActiveTab(id)
  }

  function openReview() {
    setTabs(current => current.some(tab => tab.kind === 'review')
      ? current
      : [...current, { id: 'review', kind: 'review', title: '评审说明' }])
    setActiveTab('review')
  }

  function openMatrix() {
    setTabs(current => current.some(tab => tab.kind === 'matrix')
      ? current
      : [...current, { id: 'matrix', kind: 'matrix', title: '组合矩阵' }])
    setActiveTab('matrix')
  }

  function activateTab(id: string) {
    setActiveTab(id)
    const tab = tabs.find(item => item.id === id)
    if (tab?.kind === 'result' && tab.runId) setSelectedRunId(tab.runId)
    if (tab?.kind === 'task' && tab.taskId) setSelectedTaskId(tab.taskId)
    if (tab?.kind === 'agent' && tab.agentId) setSelectedAgentId(tab.agentId)
  }

  function closeTab(id: string) {
    const index = tabs.findIndex(tab => tab.id === id)
    if (index < 0) return
    const next = tabs.filter(tab => tab.id !== id)
    setTabs(next)
    if (activeTab === id) setActiveTab(next[Math.min(index, next.length - 1)]?.id ?? '')
  }

  function closeAllTabs() {
    setTabs([])
    setActiveTab('')
  }

  function moveTab(id: string, before: string) {
    setTabs(current => {
      const from = current.findIndex(tab => tab.id === id)
      if (from < 0 || id === before) return current
      const next = [...current]
      const [moved] = next.splice(from, 1)
      const to = next.findIndex(tab => tab.id === before)
      if (to < 0) next.push(moved)
      else next.splice(to, 0, moved)
      return next
    })
  }

  async function saveAgent(draft: BenchAgentDraft, currentAgent?: BenchAgent): Promise<BenchAgent> {
    const saved = currentAgent
      ? await updateBenchAgent(currentAgent.id, draft)
      : await createBenchAgent(draft)
    setAgents(current => {
      const exists = current.some(agent => agent.id === saved.id)
      return exists ? current.map(agent => agent.id === saved.id ? saved : agent) : [...current, saved]
    })
    setSelectedAgentId(saved.id)
    setTabs(current => current.map(tab => tab.id === activeTab
      ? { ...tab, title: `Agent · ${saved.name}` }
      : tab))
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
    setTabs(current => current.filter(tab => !(tab.kind === 'agent' && tab.agentId === agent.id)))
    setSelectedAgentId('new')
    openNewAgent()
  }

  const menuItems: WorkspaceMenuItem[] = [
    { id: 'file', label: '文件', children: [
      { id: 'new-agent', label: '新建 Agent' },
      { id: 'new-tab', label: '新建标签页' },
      { id: 'close-tab', label: '关闭当前标签页', disabled: !activeTab },
      { id: 'close-all-tabs', label: '关闭全部标签页', disabled: tabs.length === 0 },
    ] },
    { id: 'view', label: '视图', children: [
      { id: 'open-task', label: '任务详情' },
      { id: 'open-result', label: '结果预览' },
      { id: 'open-review', label: '评审说明' },
      { id: 'open-matrix', label: '组合矩阵' },
      { id: 'view-separator', label: '', separator: true },
      { id: 'toggle-runs', label: `${dock.visible('runs') ? '✓ ' : ''}运行` },
      { id: 'toggle-run-info', label: `${dock.visible('run-info') ? '✓ ' : ''}运行信息` },
      { id: 'reset-layout', label: '重置布局' },
    ] },
  ]

  function selectMenu(id: string) {
    if (id === 'new-agent') openNewAgent()
    else if (id === 'new-tab') newTab()
    else if (id === 'close-tab') { if (activeTab) closeTab(activeTab) }
    else if (id === 'close-all-tabs') closeAllTabs()
    else if (id === 'open-task') { if (selectedTaskId) openTask(selectedTaskId) }
    else if (id === 'open-result') { if (selectedRunId) openResult(selectedRunId) }
    else if (id === 'open-review') openReview()
    else if (id === 'open-matrix') openMatrix()
    else if (id === 'toggle-runs') dock.toggle('runs')
    else if (id === 'toggle-run-info') dock.toggle('run-info')
    else if (id === 'reset-layout') dock.reset()
  }

  function renderTool(id: string): ReactNode {
    if (id === 'tasks') return <BenchTaskList tasks={benchTasks} agents={agents} runs={runs}
      selectedId={selectedTaskId} selectedAgentId={selectedAgentId}
      onSelect={openTask} onSelectAgent={openAgent} onCreateAgent={openNewAgent} />
    if (id === 'runs') return <BenchRunList runs={runs.filter(run => run.taskId === selectedTaskId)}
      selectedId={selectedRunId} onSelect={openResult} />
    if (id === 'run-info') return <BenchRunInfo run={selectedRun} />
    return null
  }

  function renderTabContent(): ReactNode {
    if (!currentTab) {
      return <BenchStartView title="CodeYun Bench" description="配置 Agent，选择 Harness、供应、模型和推理强度，然后启动评测。"
        task={selectedTask} run={selectedRun}
        onTask={() => selectedTask && openTask(selectedTask.id)}
        onResult={() => selectedRun && openResult(selectedRun.id)}
        onReview={openReview} />
    }
    if (currentTab.kind === 'agent') {
      if (!catalog) return <BenchMissingView message={loadError || '正在读取 Harness 与供应目录…'} />
      const agent = currentTab.agentId === 'new' ? undefined : agents.find(item => item.id === currentTab.agentId)
      if (currentTab.agentId !== 'new' && !agent) return <BenchMissingView message="Agent 不存在或已被删除。" />
      const agentTask = benchTasks.find(item => item.id === (agent?.taskId ?? selectedTaskId)) ?? initialTask
      return <BenchAgentEditor key={currentTab.id} agent={agent} catalog={catalog}
        taskId={agentTask.id} taskTitle={agentTask.title}
        onSave={saveAgent} onRun={runAgent} onDelete={removeAgent} />
    }
    if (currentTab.kind === 'task') {
      const task = benchTasks.find(item => item.id === currentTab.taskId)
      return task ? <BenchTaskView task={task} runs={runs} catalog={catalog}
        agents={agents.filter(agent => agent.taskId === task.id)}
        onOpenRun={openResult} onOpenAgent={openAgent} onCreateAgent={openNewAgent}
        instruction={instruction} onSaveInstruction={text => saveInstruction(task.id, text)} />
        : <BenchMissingView message="任务不存在或已被移除。" />
    }
    if (currentTab.kind === 'result') {
      const run = runs.find(item => item.id === currentTab.runId)
      if (!run) return <BenchMissingView message="运行结果不存在或缺少可预览产物。" />
      const html = benchRunOutputHtml[run.id]
      const src = run.outputUrl.startsWith('/') ? run.outputUrl : undefined
      if (!html && !src) return <BenchMissingView message={run.status === 'running' ? '运行尚未完成。' : '这次运行没有可预览产物。'} />
      return <BenchResultView run={run} task={benchTasks.find(item => item.id === run.taskId)} html={html} src={src} />
    }
    if (currentTab.kind === 'review') {
      return <BenchReviewView task={selectedTask} runs={runs} selectedRun={selectedRun} />
    }
    if (currentTab.kind === 'matrix') {
      return <BenchMatrixView runs={runs} onOpenRun={openResult} />
    }
    return <BenchStartView title="新标签页" description="选择要打开的视图。"
      task={selectedTask} run={selectedRun}
      onTask={() => selectedTask && openTask(selectedTask.id)}
      onResult={() => selectedRun && openResult(selectedRun.id)}
      onReview={openReview} />
  }

  return <main className="bench-workspace library-reader-theme-dialog is-reader-theme-standard">
    <div className="bench-menu-host">
      <WorkspaceMenuView items={menuItems} onSelect={selectMenu} />
    </div>
    <WorkbenchDock layout={dockState.layout} tools={dock.tools} actions={dock} request={dockState.request}
      renderTool={renderTool} renderTitle={() => null} renderActions={() => null}>
      <div className="bench-tab-strip">
        <EditorTabsView tabs={tabs} active={activeTab} label="CodeYun Bench 视图"
          onActivate={activateTab} onClose={closeTab} onMove={moveTab} />
        <button type="button" className="bench-new-tab" title="新建标签页" aria-label="新建标签页" onClick={newTab}>+</button>
      </div>
      <div className="bench-main">{renderTabContent()}</div>
    </WorkbenchDock>
  </main>
}
