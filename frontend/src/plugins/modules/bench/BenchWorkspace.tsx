import React, { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import type { DockTool } from '@/components/docking/dockLayout'
import { EditorTabsView, type EditorTab } from '@/components/editor-workspace/EditorTabsView'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { benchRunOutputHtml, benchRuns, benchTasks, harnessById, type BenchRun } from './benchData'
import {
  BenchMatrixView, BenchMissingView, BenchResultView, BenchReviewView, BenchRunInfo, BenchRunList,
  BenchStartView, BenchTaskList, BenchTaskView,
} from './BenchPanels'
import '@/features/reader/readerTheme.css'
import './benchWorkspace.css'

type BenchTabKind = 'empty' | 'task' | 'result' | 'review' | 'matrix'

interface BenchViewTab extends EditorTab {
  kind: BenchTabKind
  taskId?: string
  runId?: string
}

const benchDockTools: DockTool[] = [
  { id: 'tasks', title: '任务', icon: 'todo', position: 'left', open: true },
  { id: 'runs', title: '运行', icon: 'agent', position: 'left', open: true },
  { id: 'run-info', title: '运行信息', icon: 'info', position: 'right', open: true },
]

const initialTask = benchTasks[0]
const initialRun = benchRuns.find(run => run.status === 'success') ?? benchRuns[0]

function initialTabs(): BenchViewTab[] {
  return [
    { id: `task:${initialTask.id}`, kind: 'task', taskId: initialTask.id, title: '任务详情' },
    { id: `result:${initialRun.id}`, kind: 'result', runId: initialRun.id, title: '结果预览' },
    { id: 'review', kind: 'review', title: '评审说明' },
    { id: 'matrix', kind: 'matrix', title: '组合矩阵' },
  ]
}

/**
 * CodeYun Bench 页面骨架：左侧任务/运行工具、中央多标签视图、右侧运行信息。
 * 当前只读取 benchData.ts 的本地示例，标签与选中状态都保存在内存中。
 */
export default function BenchWorkspace() {
  const [runs, setRuns] = useState<BenchRun[]>(benchRuns)
  const [dock] = useState(() => createWorkbenchDockState(null, benchDockTools))
  const dockState = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  const [tabs, setTabs] = useState<BenchViewTab[]>(initialTabs)
  const [activeTab, setActiveTab] = useState(`task:${initialTask.id}`)
  const [selectedTaskId, setSelectedTaskId] = useState(initialTask.id)
  const [selectedRunId, setSelectedRunId] = useState(initialRun.id)
  const sequence = useRef(0)

  useEffect(() => {
    let current = true
    void fetch('/bench/runs/index.json')
      .then(response => response.ok ? response.json() : [])
      .then((rows: unknown) => {
        if (!current || !Array.isArray(rows) || rows.length === 0) return
        const loaded: BenchRun[] = rows.map(row => ({
          id: String(row.id),
          taskId: String(row.taskId ?? initialTask.id),
          harnessId: String(row.harnessId ?? 'codex-cli'),
          modelId: String(row.modelId ?? 'gpt-5.1-codex'),
          startedAt: String(row.startedAt ?? ''),
          durationMs: Number(row.durationMs ?? 0),
          status: row.status === 'success' ? 'success' : row.status === 'running' ? 'running' : 'failed',
          outputUrl: String(row.outputUrl ?? ''),
          notes: String(row.notes ?? ''),
        }))
        setRuns(loaded)
        const first = loaded[0]
        setSelectedRunId(first.id)
        setSelectedTaskId(first.taskId)
        setTabs([
          { id: `task:${first.taskId}`, kind: 'task', taskId: first.taskId, title: '任务详情' },
          { id: `result:${first.id}`, kind: 'result', runId: first.id, title: `结果 · ${harnessById(first.harnessId)?.name ?? first.harnessId}` },
          { id: 'review', kind: 'review', title: '评审说明' },
          { id: 'matrix', kind: 'matrix', title: '组合矩阵' },
        ])
        setActiveTab(`result:${first.id}`)
      })
      .catch(() => { /* 没有发布目录时继续使用示例数据 */ })
    return () => { current = false }
  }, [])

  const selectedTask = benchTasks.find(task => task.id === selectedTaskId)
  const selectedRun = runs.find(run => run.id === selectedRunId)
  const currentTab = tabs.find(tab => tab.id === activeTab)

  function newTab() {
    const id = `empty:${++sequence.current}`
    setTabs(current => [...current, { id, kind: 'empty', title: '新标签页' }])
    setActiveTab(id)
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

  function openResult(runId: string) {
    const run = runs.find(item => item.id === runId)
    if (!run) return
    const id = `result:${run.id}`
    setSelectedRunId(run.id)
    setSelectedTaskId(run.taskId)
    setTabs(current => current.some(tab => tab.id === id)
      ? current
      : [...current, { id, kind: 'result', runId: run.id, title: `结果 · ${harnessById(run.harnessId)?.name ?? run.harnessId}` }])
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

  const menuItems: WorkspaceMenuItem[] = [
    { id: 'file', label: '文件', children: [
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
      { id: 'toggle-run-info', label: `${dock.visible('run-info') ? '✓ ' : ''}运行信息` },
      { id: 'reset-layout', label: '重置布局' },
    ] },
  ]

  function selectMenu(id: string) {
    if (id === 'new-tab') newTab()
    else if (id === 'close-tab') { if (activeTab) closeTab(activeTab) }
    else if (id === 'close-all-tabs') closeAllTabs()
    else if (id === 'open-task') { if (selectedTaskId) openTask(selectedTaskId) }
    else if (id === 'open-result') { if (selectedRunId) openResult(selectedRunId) }
    else if (id === 'open-review') openReview()
    else if (id === 'open-matrix') openMatrix()
    else if (id === 'toggle-run-info') dock.toggle('run-info')
    else if (id === 'reset-layout') dock.reset()
  }

  function renderTool(id: string): ReactNode {
    if (id === 'tasks') return <BenchTaskList tasks={benchTasks} selectedId={selectedTaskId} onSelect={openTask} />
    if (id === 'runs') return <BenchRunList runs={runs} selectedId={selectedRunId} onSelect={openResult} />
    if (id === 'run-info') return <BenchRunInfo run={selectedRun} />
    return null
  }

  function renderTabContent(): ReactNode {
    if (!currentTab) {
      return <BenchStartView title="CodeYun Bench" description="查看评测任务与运行结果。"
        task={selectedTask} run={selectedRun}
        onTask={() => selectedTask && openTask(selectedTask.id)}
        onResult={() => selectedRun && openResult(selectedRun.id)}
        onReview={openReview} />
    }
    if (currentTab.kind === 'task') {
      const task = benchTasks.find(item => item.id === currentTab.taskId)
      return task ? <BenchTaskView task={task} runs={runs} onOpenRun={openResult} />
        : <BenchMissingView message="任务不存在或已被移除。" />
    }
    if (currentTab.kind === 'result') {
      const run = runs.find(item => item.id === currentTab.runId)
      if (!run) return <BenchMissingView message="运行结果不存在或缺少可预览产物。" />
      const html = benchRunOutputHtml[run.id]
      const src = run.outputUrl.startsWith('/') ? run.outputUrl : undefined
      if (!html && !src) return <BenchMissingView message="运行结果不存在或缺少可预览产物。" />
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
