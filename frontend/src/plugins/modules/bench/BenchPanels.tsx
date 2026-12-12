import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { PlateEditor, type PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import LingnetMarkdownContent from '@/components/rich-text/LingnetMarkdownContent'
import {
  fetchBenchTaskFile, fetchBenchTaskFiles, fetchBenchTaskRaw,
  type BenchTaskFile, type BenchTaskFileContent,
} from './benchApi'
import { benchRunOutputHtml, harnessById, modelById, type BenchRun, type BenchTask } from './benchData'

/** Older run records store a CLI id; show the harness name users recognize. */
const harnessAlias: Record<string, string> = {
  'codex-cli': 'Codex CLI',
  'deepseek-cli': 'DeepSeek Harness',
}

const providerAlias: Record<string, string> = {
  'opencode-go': 'OpenCode Go',
  'origincode': 'Origincode',
  'deepseek': 'DeepSeek',
  'openai': 'OpenAI',
  'anthropic': 'Anthropic',
}

export const runStatusLabel: Record<BenchRun['status'], string> = {
  success: '成功',
  failed: '失败',
  running: '运行中',
}

const PANEL_WIDTH_KEY = 'codeyun.bench.panelWidth.v1'
const PANEL_WIDTH_DEFAULT = 250
const PANEL_WIDTH_MIN = 190
const CONTENT_MIN = 320

function restoredPanelWidth(): number {
  try {
    const saved = Number(localStorage.getItem(PANEL_WIDTH_KEY))
    if (Number.isFinite(saved) && saved >= PANEL_WIDTH_MIN) return saved
  } catch { /* Default width is fine. */ }
  return PANEL_WIDTH_DEFAULT
}

export function formatDuration(ms: number): string {
  if (!ms) return '—'
  if (ms < 1000) return `${Math.round(ms)} ms`
  const seconds = ms / 1000
  if (seconds < 60) return `${singleUnit(seconds)} s`
  const minutes = seconds / 60
  if (minutes < 60) return `${singleUnit(minutes)} min`
  return `${singleUnit(minutes / 60)} h`
}

/** 保留一位小数，整数时去掉 .0，保证时长只用一个单位。 */
function singleUnit(value: number): string {
  const rounded = Math.round(value * 10) / 10
  return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1)
}

/** 运行开始时间按浏览器本地时区显示，精确到分钟。 */
export function formatStartTime(value: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function runHarnessLabel(run: BenchRun): string {
  const alias = harnessAlias[run.harnessLabel ?? '']
  const base = alias || run.harnessLabel || harnessById(run.harnessId)?.name || run.harnessId
  const version = run.harnessVersion || harnessById(run.harnessId)?.version || ''
  return version && !base.includes(version) ? `${base} ${version}` : base
}

export function runModelLabel(run: BenchRun): string {
  return modelById(run.modelId)?.name || run.modelLabel || run.modelId
}

export function runProviderLabel(run: BenchRun): string {
  const raw = run.resourceLabel || run.resourceId || ''
  return providerAlias[raw] || raw || '—'
}

interface TaskTreeNode extends BenchTaskFile {
  children: TaskTreeNode[]
}

function buildTaskTree(files: readonly BenchTaskFile[]): TaskTreeNode[] {
  const nodes = new Map<string, TaskTreeNode>()
  for (const file of files) nodes.set(file.path, { ...file, children: [] })
  const roots: TaskTreeNode[] = []
  for (const node of nodes.values()) {
    const cut = node.path.lastIndexOf('/')
    const parent = cut >= 0 ? nodes.get(node.path.slice(0, cut)) : undefined
    if (parent) parent.children.push(node)
    else roots.push(node)
  }
  const sort = (items: TaskTreeNode[]) => {
    items.sort((left, right) => left.kind === right.kind
      ? left.name.localeCompare(right.name, 'zh-CN', { numeric: true })
      : left.kind === 'dir' ? -1 : 1)
    items.forEach(item => sort(item.children))
  }
  sort(roots)
  return roots
}

function formatFileSize(bytes: number): string {
  if (!bytes) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function TaskTreeRows({ nodes, depth, expanded, selected, onToggle, onSelect }: {
  nodes: readonly TaskTreeNode[]
  depth: number
  expanded: ReadonlySet<string>
  selected: string
  onToggle: (path: string) => void
  onSelect: (path: string) => void
}) {
  return <>{nodes.map(node => {
    const open = expanded.has(node.path)
    const isDir = node.kind === 'dir'
    return <React.Fragment key={node.path}>
      <button type="button" className="bench-tree-row"
        style={{ paddingLeft: `${8 + depth * 14}px` }}
        aria-expanded={isDir ? open : undefined}
        aria-current={!isDir && node.path === selected ? 'true' : undefined}
        onClick={() => isDir ? onToggle(node.path) : onSelect(node.path)}>
        <span className={`bench-tree-caret${isDir ? ' is-dir' : ''}`} aria-hidden="true" />
        <span className="bench-tree-name">{node.name}</span>
      </button>
      {isDir && open && <TaskTreeRows nodes={node.children} depth={depth + 1} expanded={expanded}
        selected={selected} onToggle={onToggle} onSelect={onSelect} />}
    </React.Fragment>
  })}</>
}

export function BenchTaskView({ task, tasks, selectedTaskId, onSelectTask, instruction,
  defaultInstruction, onSaveInstruction, detail, deliveriesActive, runsActive,
  onClearDetail, onOpenDeliveries, onOpenRuns }: {
  task: BenchTask
  tasks: readonly BenchTask[]
  selectedTaskId: string
  onSelectTask: (id: string) => void
  instruction: string
  defaultInstruction: string
  onSaveInstruction: (text: string) => Promise<void>
  detail?: React.ReactNode
  deliveriesActive: boolean
  runsActive: boolean
  onClearDetail: () => void
  onOpenDeliveries: () => void
  onOpenRuns: () => void
}) {
  const [files, setFiles] = useState<BenchTaskFile[]>([])
  const [filesError, setFilesError] = useState('')
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set(['environment', 'tests']))
  const [selectedPath, setSelectedPath] = useState('instruction.md')
  const [content, setContent] = useState<BenchTaskFileContent>()
  const [fileError, setFileError] = useState('')
  const [loadingFile, setLoadingFile] = useState(false)
  const [imageUrl, setImageUrl] = useState('')
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(instruction)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [panelWidth, setPanelWidth] = useState(restoredPanelWidth)
  const [resizing, setResizing] = useState(false)
  const workspace = useRef<HTMLDivElement>(null)
  const panel = useRef<HTMLElement>(null)
  const resize = useRef<{ id: number; startX: number; startWidth: number } | null>(null)
  const editor = useRef<PlateEditorHandle>(null)

  const tree = useMemo(() => buildTaskTree(files), [files])
  const selected = files.find(file => file.path === selectedPath)
  const isInstruction = selectedPath === 'instruction.md'
  const overridden = instruction.trim() !== defaultInstruction.trim()

  useEffect(() => {
    let active = true
    setFilesError('')
    void fetchBenchTaskFiles(task.id)
      .then(rows => { if (active) setFiles(rows) })
      .catch((cause: unknown) => {
        if (active) setFilesError(cause instanceof Error ? cause.message : '任务包读取失败。')
      })
    return () => { active = false }
  }, [task.id])

  useEffect(() => {
    if (isInstruction || !selected) return
    let active = true
    let objectUrl = ''
    setContent(undefined)
    setFileError('')
    setImageUrl('')
    setLoadingFile(selected.kind === 'text' || selected.kind === 'image')
    if (selected.kind === 'text') {
      void fetchBenchTaskFile(task.id, selected.path)
        .then(data => { if (active) setContent(data) })
        .catch((cause: unknown) => {
          if (active) setFileError(cause instanceof Error ? cause.message : '文件读取失败。')
        })
        .finally(() => { if (active) setLoadingFile(false) })
    } else if (selected.kind === 'image') {
      void fetchBenchTaskRaw(task.id, selected.path)
        .then(blob => {
          if (!active) return
          objectUrl = URL.createObjectURL(blob)
          setImageUrl(objectUrl)
        })
        .catch((cause: unknown) => {
          if (active) setFileError(cause instanceof Error ? cause.message : '图片读取失败。')
        })
        .finally(() => { if (active) setLoadingFile(false) })
    }
    return () => {
      active = false
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [task.id, selectedPath, selected, isInstruction])

  useEffect(() => {
    try { localStorage.setItem(PANEL_WIDTH_KEY, String(Math.round(panelWidth))) } catch { /* Width is optional. */ }
  }, [panelWidth])

  useEffect(() => {
    const node = workspace.current
    if (!node) return
    const observer = new ResizeObserver(() => setPanelWidth(current => clampPanelWidth(current)))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  function clampPanelWidth(width: number): number {
    const total = workspace.current?.getBoundingClientRect().width ?? 1200
    const maximum = Math.max(PANEL_WIDTH_MIN, Math.min(total - CONTENT_MIN, total * .6))
    return Math.min(Math.max(width, PANEL_WIDTH_MIN), maximum)
  }

  function startResize(event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return
    event.preventDefault()
    resize.current = {
      id: event.pointerId,
      startX: event.clientX,
      startWidth: panel.current?.getBoundingClientRect().width ?? panelWidth,
    }
    event.currentTarget.setPointerCapture(event.pointerId)
    setResizing(true)
  }

  function continueResize(event: React.PointerEvent<HTMLDivElement>) {
    const session = resize.current
    if (!session || session.id !== event.pointerId) return
    if (!(event.buttons & 1)) {
      finishResize()
      return
    }
    setPanelWidth(clampPanelWidth(session.startWidth + event.clientX - session.startX))
  }

  function finishResize() {
    if (!resize.current) return
    resize.current = null
    setResizing(false)
  }

  function toggleDir(path: string) {
    setExpanded(current => {
      const next = new Set(current)
      if (next.has(path)) next.delete(path)
      else next.add(path)
      return next
    })
  }

  function selectFile(path: string) {
    if (editing) setEditing(false)
    onClearDetail()
    setSelectedPath(path)
  }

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

  return <div ref={workspace} className={`bench-task-view${resizing ? ' is-resizing' : ''}`}
    style={{ '--bench-panel-width': `${panelWidth}px` } as React.CSSProperties}>
    <aside ref={panel} className="bench-tool-panel" aria-label="题目与任务结构">
      <div className="bench-task-list">
        <div className="bench-file-tree-head"><span>题目</span></div>
        {tasks.map(item => <button key={item.id} type="button" className="bench-tree-row bench-task-row"
          aria-current={item.id === selectedTaskId ? 'true' : undefined}
          onClick={() => onSelectTask(item.id)}>{item.title}</button>)}
      </div>
      <div className="bench-task-resources">
        <button type="button" className="bench-tree-row bench-delivery-link"
          aria-current={runsActive ? 'true' : undefined} onClick={onOpenRuns}>
          <span className="bench-runs-mark" aria-hidden="true" />
          <span className="bench-tree-name">运行</span>
        </button>
        <button type="button" className="bench-tree-row bench-delivery-link"
          aria-current={deliveriesActive ? 'true' : undefined} onClick={onOpenDeliveries}>
          <span className="bench-delivery-mark" aria-hidden="true" />
          <span className="bench-tree-name">交付预览</span>
        </button>
        <div className="bench-file-tree-head"><span className="bench-mono">task/</span></div>
        {filesError
          ? <p className="bench-file-tree-error">{filesError}</p>
          : <TaskTreeRows nodes={tree} depth={0} expanded={expanded}
            selected={detail ? '' : selectedPath} onToggle={toggleDir} onSelect={selectFile} />}
      </div>
    </aside>
    <div className="bench-splitter" role="separator" aria-label="调整工具面板宽度" aria-orientation="vertical"
      aria-valuemin={PANEL_WIDTH_MIN} aria-valuenow={Math.round(panelWidth)} tabIndex={0}
      onPointerDown={startResize} onPointerMove={continueResize} onPointerUp={finishResize}
      onPointerCancel={finishResize} onLostPointerCapture={finishResize}
      onDoubleClick={() => setPanelWidth(PANEL_WIDTH_DEFAULT)}
      onKeyDown={event => {
        if (event.key === 'Home') {
          event.preventDefault()
          setPanelWidth(PANEL_WIDTH_DEFAULT)
          return
        }
        const step = event.key === 'ArrowLeft' ? -16 : event.key === 'ArrowRight' ? 16 : 0
        if (!step) return
        event.preventDefault()
        setPanelWidth(current => clampPanelWidth(current + step))
      }} />
    <section className="bench-file-pane">
      {detail ?? <>
      <div className="bench-file-bar">
        <span className="bench-file-path">{selectedPath}</span>
        {selected && <span className="bench-file-size">{formatFileSize(selected.size)}</span>}
        {isInstruction && overridden && <span className="bench-file-state">已修改</span>}
        {isInstruction && !editing && <button type="button" className="bench-link bench-file-action"
          onClick={() => { setDraft(instruction); setError(''); setEditing(true) }}>编辑</button>}
      </div>
      <div className="bench-file-body">
        {isInstruction
          ? editing
            ? <form className="bench-instruction-form" onSubmit={event => { event.preventDefault(); void saveInstruction() }}>
              <div className="bench-instruction-editor">
                <PlateEditor ref={editor} modelValue={instruction} markdown readOnly={busy}
                  onModelValueChange={setDraft} onSave={() => void saveInstruction()} />
              </div>
              {error && <p className="bench-form-message is-error" role="alert">{error}</p>}
              <div className="bench-form-actions">
                <button type="submit" className="bench-action is-primary" disabled={busy || !draft.trim()}>
                  {busy ? '保存中…' : '保存'}
                </button>
                <button type="button" className="bench-action" disabled={busy}
                  onClick={() => { setEditing(false); setError('') }}>取消</button>
                <span className="bench-form-note">运行使用保存后的说明，原任务包文件不变。</span>
              </div>
            </form>
            : <div className="bench-file-markdown"><LingnetMarkdownContent text={instruction} /></div>
          : !selected
            ? <p className="bench-muted">正在读取任务包…</p>
            : loadingFile
              ? <p className="bench-muted">读取中…</p>
              : fileError
                ? <p className="bench-form-message is-error" role="alert">{fileError}</p>
                : selected.kind === 'image'
                  ? imageUrl
                    ? <div className="bench-file-image"><img src={imageUrl} alt={selected.name} /></div>
                    : <p className="bench-muted">图片读取失败。</p>
                  : selected.kind === 'text'
                    ? content
                      ? <>
                        {content.truncated && <p className="bench-file-note">文件较大，仅显示前 512 KB。</p>}
                        {content.text ? <pre className="bench-file-code">{content.text}</pre> : <p className="bench-muted">文件为空。</p>}
                      </>
                      : <p className="bench-muted">文件读取失败。</p>
                    : <p className="bench-file-empty">{selected.kind === 'pdf' ? 'PDF 原文件不在页面内展开。' : '二进制文件不在页面内展开。'}</p>}
      </div>
      </>}
    </section>
  </div>
}


/** 运行清单：主区域表格，点击任意一行查看该次结果。 */
export function BenchRunsView({ task, runs, onOpenRun, onCompose }: {
  task: BenchTask
  runs: readonly BenchRun[]
  onOpenRun: (id: string) => void
  onCompose: () => void
}) {
  const taskRuns = runs.filter(run => run.taskId === task.id)
  return <div className="bench-runs-view">
    <header className="bench-runs-head">
      <h1>运行</h1>
      <button type="button" className="bench-action is-primary" onClick={onCompose}>新建运行</button>
    </header>
    {taskRuns.length === 0
      ? <p className="bench-muted bench-runs-empty">还没有运行记录。</p>
      : <div className="bench-runs-table-wrap">
        <table className="bench-runs-table">
          <thead><tr>
            <th>提交时间</th>
            <th>时长</th>
            <th>Harness</th>
            <th>供应</th>
            <th>模型</th>
            <th>推理强度</th>
            <th>状态</th>
          </tr></thead>
          <tbody>{taskRuns.map(run => {
            const harness = runHarnessLabel(run)
            const provider = runProviderLabel(run)
            const model = runModelLabel(run)
            const effort = run.effort?.trim() || '默认'
            const title = [run.id, formatStartTime(run.startedAt), harness, provider, model, effort,
              runStatusLabel[run.status]].filter(Boolean).join(' · ')
            return <tr key={run.id} tabIndex={0} title={title}
              onClick={() => onOpenRun(run.id)}
              onKeyDown={event => {
                if (event.key !== 'Enter' && event.key !== ' ') return
                event.preventDefault()
                onOpenRun(run.id)
              }}>
              <td><time dateTime={run.startedAt || undefined}>{formatStartTime(run.startedAt)}</time></td>
              <td>{formatDuration(run.durationMs)}</td>
              <td>{harness}</td>
              <td>{provider}</td>
              <td>{model}</td>
              <td>{effort}</td>
              <td><span className={`bench-runs-status is-${run.status}`}>
                <span className={`bench-status-dot is-${run.status}`} aria-hidden="true" />
                {runStatusLabel[run.status]}
              </span></td>
            </tr>
          })}</tbody>
        </table>
      </div>}
  </div>
}


interface Delivery {
  key: string
  run: BenchRun
}

const DELIVERY_WIDTH = 1280

function deliverySource(run: BenchRun): { src?: string; html?: string } {
  const src = run.outputUrl.startsWith('/') ? run.outputUrl : undefined
  return { src, html: src ? undefined : benchRunOutputHtml[run.id] }
}

/** 每个 Harness × 供应 × 模型 × 推理强度只展示最新一份可用交付。 */
function latestDeliveries(runs: readonly BenchRun[]): Delivery[] {
  const groups = new Map<string, BenchRun>()
  for (const run of runs) {
    const key = `${run.harnessId}:${run.resourceId ?? ''}:${run.modelId}:${run.effort ?? ''}`
    const current = groups.get(key)
    if (!current) {
      groups.set(key, run)
      continue
    }
    const currentReady = Boolean(deliverySource(current).src || deliverySource(current).html)
    const nextReady = Boolean(deliverySource(run).src || deliverySource(run).html)
    if ((nextReady && !currentReady) || (nextReady === currentReady && run.startedAt > current.startedAt)) {
      groups.set(key, run)
    }
  }
  return [...groups.entries()]
    .map(([key, run]) => ({ key, run }))
    .sort((left, right) => right.run.startedAt.localeCompare(left.run.startedAt))
}

/** 交付页面按 1280×800 渲染，缩放到卡片宽度，保留桌面排版。 */
function BenchDeliveryPreview({ src, html, title }: { src?: string; html?: string; title: string }) {
  const host = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(0)
  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const update = () => setScale(element.clientWidth / DELIVERY_WIDTH)
    update()
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return <div ref={host} className="bench-delivery-preview">
    <iframe className="bench-delivery-frame" title={`${title} 页面预览`}
      sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads"
      referrerPolicy="no-referrer" loading="lazy" scrolling="no" tabIndex={-1} aria-hidden="true"
      style={{ transform: `scale(${scale})`, visibility: scale ? 'visible' : 'hidden' }}
      {...(src ? { src } : { srcDoc: html ?? '' })} />
  </div>
}

function BenchDeliveryCard({ run, onOpen }: { run: BenchRun; onOpen: () => void }) {
  const { src, html } = deliverySource(run)
  const ready = Boolean(src || html)
  const harness = runHarnessLabel(run)
  const model = runModelLabel(run)
  const title = model ? `${harness} · ${model}` : harness
  const started = formatStartTime(run.startedAt)
  const status = run.status === 'success' ? '' : runStatusLabel[run.status]
  const meta = [
    started && `开始 ${started}`,
    run.durationMs ? formatDuration(run.durationMs) : '',
    status,
  ].filter(Boolean).join(' · ')
  return <article className={`bench-delivery-card${ready ? '' : ' is-empty'}`}>
    <div className="bench-delivery-head">
      <span className="bench-delivery-agent">{title}</span>
      <span className="bench-delivery-meta">{meta}</span>
    </div>
    {ready
      ? <BenchDeliveryPreview src={src} html={html} title={title} />
      : <div className="bench-delivery-empty">
        {run.status === 'running' ? '运行中，暂无交付' : '没有可预览的交付'}
      </div>}
    {ready && <button type="button" className="bench-delivery-hit" title="打开完整页面"
      aria-label={`打开 ${title} 的交付页面`} onClick={onOpen} />}
  </article>
}

export function BenchDeliveriesView({ task, runs, onOpenRun }: {
  task: BenchTask
  runs: readonly BenchRun[]
  onOpenRun: (id: string) => void
}) {
  const deliveries = useMemo(
    () => latestDeliveries(runs.filter(run => run.taskId === task.id)),
    [runs, task.id],
  )
  if (!deliveries.length) {
    return <div className="bench-deliveries">
      <p className="bench-muted bench-deliveries-empty">还没有运行记录。</p>
    </div>
  }
  return <div className="bench-deliveries">
    <div className="bench-deliveries-grid">
      {deliveries.map(({ key, run }) => <BenchDeliveryCard key={key} run={run}
        onOpen={() => onOpenRun(run.id)} />)}
    </div>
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
                title={[run.id, formatStartTime(run.startedAt) && `开始 ${formatStartTime(run.startedAt)}`,
                  formatDuration(run.durationMs)].filter(Boolean).join(' · ')}
                onClick={() => onOpenRun(run.id)}>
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

export function BenchResultView({ run, task, html, src, onBack }: {
  run: BenchRun
  task?: BenchTask
  html?: string
  src?: string
  onBack?: () => void
}) {
  const started = formatStartTime(run.startedAt)
  return <div className="bench-preview">
    <div className="bench-preview-bar">
      {onBack && <button type="button" className="bench-back" onClick={onBack}>← 返回</button>}
      <span className={`bench-status is-${run.status}`}>{runStatusLabel[run.status]}</span>
      <span>{task?.title ?? run.taskId}</span>
      <span className="bench-preview-meta">
        {started && `开始 ${started} · `}{runHarnessLabel(run)} · {run.resourceLabel ?? run.resourceId ?? ''} · {runModelLabel(run)} · {formatDuration(run.durationMs)}
      </span>
      {src && <a className="bench-preview-open" href={src} target="_blank" rel="noreferrer">新窗口打开</a>}
    </div>
    {run.status !== 'success' && run.notes && <p className="bench-preview-notes">{run.notes}</p>}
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
        <h1>评审说明</h1>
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
        {!taskRuns.length && <p className="bench-muted">还没有运行记录。完成后在运行清单里选择一次结果。</p>}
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

export function BenchMissingView({ message }: { message: string }) {
  return <div className="bench-empty"><h2>内容不可用</h2><p>{message}</p></div>
}
