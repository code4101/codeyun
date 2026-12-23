import React, { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { PlateEditor, type PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import LingnetMarkdownContent from '@/components/rich-text/LingnetMarkdownContent'
import {
  fetchBenchTaskFile, fetchBenchTaskFiles, fetchBenchTaskRaw,
  type BenchCatalog, type BenchRunDraft, type BenchTaskFile, type BenchTaskFileContent, type BenchTaskVersion,
} from './benchApi'
import { benchRunOutputHtml, harnessById, modelById, type BenchRun, type BenchTask } from './benchData'
import BenchCodeView from './BenchCodeView'
import { BenchRunEditor } from './BenchRunEditor'
import {
  DEFAULT_RUN_FILTERS, EMPTY_RUN_FILTERS, RUN_FILTER_KEYS, readBenchTaskView, writeBenchTaskView,
  type BenchRunsViewMode, type RunFilterKey, type RunFilters,
} from './benchViewState'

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

/** Failure text shared by run rows and the run detail fallback view. */
export function runFailureReason(run: BenchRun): string {
  const notes = run.notes.trim()
  const check = run.check?.output?.trim() ?? ''
  if (notes && check && notes.includes('结构检查')) return `${notes} ${check}`
  return notes || check
}

/** 普通左键在当前页面打开；带修饰键或中键保留浏览器原生链接行为。 */
function activateRunLink(event: React.MouseEvent<HTMLAnchorElement>, runId: string,
  onOpenRun: (id: string) => void) {
  if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  onOpenRun(runId)
}

function openRunLinkInNewTab(href: string) {
  window.open(href, '_blank', 'noopener')
}

/** 行内非链接文字区域沿用整行可点行为，修饰键点击时同样打开新标签页。 */
function activateRunRow(event: React.MouseEvent<HTMLTableRowElement>, runId: string, href: string,
  onOpenRun: (id: string) => void) {
  if (event.defaultPrevented || event.button !== 0
      || (event.target instanceof Element && event.target.closest('a.bench-runs-open, button'))) return
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
    event.preventDefault()
    openRunLinkInNewTab(href)
    return
  }
  onOpenRun(runId)
}

function activateRunRowAux(event: React.MouseEvent<HTMLTableRowElement>, href: string) {
  if (event.button !== 1
      || (event.target instanceof Element && event.target.closest('a.bench-runs-open, button'))) return
  event.preventDefault()
  openRunLinkInNewTab(href)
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

/** 运行时长统一换算为分钟，固定保留两位小数。 */
export function formatDurationMinutes(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 0) return '—'
  return (ms / 60000).toFixed(2)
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
  return run.modelLabel || modelById(run.modelId)?.name || run.modelId
}

export function runProviderLabel(run: BenchRun): string {
  const raw = run.resourceLabel || run.resourceId || ''
  return providerAlias[raw] || raw || '—'
}

export function runTaskVersionLabel(run: BenchRun): string {
  return run.taskVersion?.trim() || '未记录'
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

/** 版本属于单个题目，徽标紧跟在题目名后，不放在题目分组标题上。 */
function TaskVersionBadge({ version }: { version?: BenchTaskVersion }) {
  if (!version) return null
  const dirty = version.dirty || !!version.error
  const title = version.error || (version.dirtyFiles.length
    ? `未提交：${version.dirtyFiles.join('、')}`
    : undefined)
  const label = version.error ? '版本不可用' : version.dirty ? '未提交' : version.versionLabel || '无版本'
  return <span className={`bench-task-version-badge${dirty ? ' is-dirty' : ''}`} title={title}>{label}</span>
}

export function BenchTaskView({ task, tasks, versions, selectedTaskId, onSelectTask, instruction,
  defaultInstruction, version, onSaveInstruction, detail, runsActive,
  onClearDetail, onOpenRuns }: {
  task: BenchTask
  tasks: readonly BenchTask[]
  versions: Record<string, BenchTaskVersion>
  selectedTaskId: string
  onSelectTask: (id: string) => void
  instruction: string
  defaultInstruction: string
  version?: BenchTaskVersion
  onSaveInstruction: (text: string) => Promise<void>
  detail?: React.ReactNode
  runsActive: boolean
  onClearDetail: () => void
  onOpenRuns: () => void
}) {
  const [files, setFiles] = useState<BenchTaskFile[]>([])
  const [filesError, setFilesError] = useState('')
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(() => new Set(
    readBenchTaskView(task.id).expanded ?? ['environment', 'tests']))
  const [selectedPath, setSelectedPath] = useState(() => readBenchTaskView(task.id).filePath || 'instruction.md')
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
    if (files.length && !files.some(file => file.path === selectedPath)) setSelectedPath('instruction.md')
  }, [files, selectedPath])

  useEffect(() => {
    writeBenchTaskView(task.id, { filePath: selectedPath })
  }, [task.id, selectedPath])

  useEffect(() => {
    writeBenchTaskView(task.id, { expanded: [...expanded] })
  }, [task.id, expanded])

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
      <section className="bench-panel-section bench-task-section" aria-label="题目">
        <div className="bench-panel-head"><span>题目</span></div>
        <div className="bench-task-list">
          {tasks.map(item => <button key={item.id} type="button" className="bench-tree-row bench-task-row"
            aria-current={item.id === selectedTaskId ? 'true' : undefined}
            onClick={() => onSelectTask(item.id)}>
            <span className="bench-task-row-name">{item.title}</span>
            <TaskVersionBadge version={versions[item.id]} />
          </button>)}
        </div>
      </section>
      <section className="bench-panel-section bench-files-section" aria-label="目录与运行">
        <div className="bench-panel-head">
          <span>目录</span>
          <button type="button" className="bench-panel-action"
            aria-current={runsActive ? 'true' : undefined} onClick={onOpenRuns}>
            <span className="bench-runs-mark" aria-hidden="true" />
            <span>运行记录</span>
          </button>
        </div>
        <div className="bench-task-resources">
          {filesError
            ? <p className="bench-file-tree-error">{filesError}</p>
            : <TaskTreeRows nodes={tree} depth={0} expanded={expanded}
              selected={detail ? '' : selectedPath} onToggle={toggleDir} onSelect={selectFile} />}
        </div>
      </section>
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
      <div className={`bench-file-body${!isInstruction && selected?.kind === 'text' ? ' is-code' : ''}`}>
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
                <span className="bench-form-note">保存会修改题目包；提交 Git 后才能运行该版本。</span>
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
                        {content.text ? <BenchCodeView text={content.text} path={selected.path} /> : <p className="bench-muted">文件为空。</p>}
                      </>
                      : <p className="bench-muted">文件读取失败。</p>
                    : <p className="bench-file-empty">{selected.kind === 'pdf' ? 'PDF 原文件不在页面内展开。' : '二进制文件不在页面内展开。'}</p>}
      </div>
      </>}
    </section>
  </div>
}


const RUNS_PAGE_SIZE_FALLBACK = 20
const RUNS_PAGE_SIZE_MAX = 200
const RUNS_HEADER_HEIGHT_FALLBACK = 31
const RUNS_ROW_HEIGHT_FALLBACK = 35
const RUNS_PAGER_HEIGHT = 45
const RUNS_TOP_PADDING = 14
const RUNS_BOTTOM_GAP = 12
const RUNS_SHEET_BORDER = 2

/** 按运行记录区域的实际可用高度计算每页条数，让表格铺满可用高度且不产生内部纵向滚动。 */
function measureRunsPageSize(view: HTMLElement, compose: HTMLElement | null, table: HTMLTableElement | null,
  total: number): number {
  const headerHeight = table?.querySelector('thead tr')?.getBoundingClientRect().height || RUNS_HEADER_HEIGHT_FALLBACK
  const rowHeight = table?.querySelector('tbody tr:not(.bench-runs-empty-row)')?.getBoundingClientRect().height
    || RUNS_ROW_HEIGHT_FALLBACK
  const viewbar = view.querySelector<HTMLElement>('.bench-runs-viewbar')
  const viewbarHeight = viewbar
    ? viewbar.getBoundingClientRect().height + (Number.parseFloat(getComputedStyle(viewbar).marginBottom) || 0)
    : 0
  const budget = view.clientHeight - (compose?.offsetHeight ?? 0) - viewbarHeight
    - RUNS_TOP_PADDING - RUNS_BOTTOM_GAP - RUNS_SHEET_BORDER
  const fittedWithoutPager = Math.floor((budget - headerHeight) / rowHeight)
  const fittedWithPager = Math.floor((budget - headerHeight - RUNS_PAGER_HEIGHT) / rowHeight)
  const fitted = total <= fittedWithoutPager ? fittedWithoutPager : fittedWithPager
  return Math.max(1, Math.min(RUNS_PAGE_SIZE_MAX, fitted))
}

interface ColumnFilterOption {
  value: string
  label: string
  count: number
}

function runFilterValues(run: BenchRun): RunFilters {
  return {
    favorite: run.favorite ? '1' : '',
    version: runTaskVersionLabel(run),
    harness: runHarnessLabel(run),
    provider: runProviderLabel(run),
    model: runModelLabel(run),
    effort: run.effort?.trim() || '默认',
    status: run.status,
  }
}

function runFilterLabel(key: RunFilterKey, value: string): string {
  return key === 'status' ? runStatusLabel[value as BenchRun['status']] ?? value : value
}

function buildRunFilterOptions(runs: readonly BenchRun[], key: RunFilterKey): ColumnFilterOption[] {
  const counts = new Map<string, number>()
  for (const run of runs) {
    const value = runFilterValues(run)[key]
    counts.set(value, (counts.get(value) ?? 0) + 1)
  }
  const values = key === 'status'
    ? (['success', 'failed', 'running'] as const).filter(value => counts.has(value))
    : [...counts.keys()]
  return [
    { value: '', label: '全部', count: runs.length },
    ...values.map(value => ({ value, label: runFilterLabel(key, value), count: counts.get(value) ?? 0 })),
  ]
}

/** 列头筛选：点击字段名直接展开选单，不额外占用表格上方的空间。 */
function BenchColumnFilter({ label, fullLabel = label, value, options, onChange }: {
  label: string
  fullLabel?: string
  value: string
  options: readonly ColumnFilterOption[]
  onChange: (value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [place, setPlace] = useState<{ left: number; top: number; maxHeight: number } | null>(null)
  const listId = useId()
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const selectedIndex = options.findIndex(option => option.value === value)
  const selected = selectedIndex >= 0 ? options[selectedIndex] : options[0]
  const activeIndex = Math.min(active, Math.max(0, options.length - 1))

  function close() {
    setOpen(false)
    setPlace(null)
  }

  function show() {
    if (!options.length) return
    setOpen(true)
    setActive(Math.max(0, selectedIndex))
  }

  function pick(option: ColumnFilterOption | undefined) {
    if (!option) return
    onChange(option.value)
    close()
    triggerRef.current?.focus()
  }

  function move(delta: number) {
    if (!options.length) return
    setActive(index => (index + delta + options.length) % options.length)
  }

  useEffect(() => {
    if (!open) return
    function outside(event: PointerEvent) {
      const target = event.target as Node | null
      if (target && (triggerRef.current?.contains(target) || menuRef.current?.contains(target))) return
      close()
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  useEffect(() => {
    if (!open) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      close()
      triggerRef.current?.focus()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [open])

  useEffect(() => {
    if (!open) return
    menuRef.current?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [open, activeIndex])

  useLayoutEffect(() => {
    if (!open) return
    function position() {
      const anchor = triggerRef.current?.getBoundingClientRect()
      const menu = menuRef.current
      if (!anchor || !menu) return
      const margin = 8
      const gap = 4
      const below = window.innerHeight - anchor.bottom - margin - gap
      const above = anchor.top - margin - gap
      const contentHeight = menu.scrollHeight + 2
      const maxAvailable = Math.max(80, Math.min(280, Math.max(below, above)))
      const visibleHeight = Math.min(contentHeight, maxAvailable)
      const up = below < visibleHeight && above > below
      const maxHeight = Math.max(80, Math.min(280, up ? above : below))
      const left = Math.max(margin, Math.min(anchor.left, window.innerWidth - menu.offsetWidth - margin))
      const top = up
        ? Math.max(margin, anchor.top - Math.min(contentHeight, maxHeight) - gap)
        : anchor.bottom + gap
      setPlace({ left, top, maxHeight })
    }
    position()
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    return () => {
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
    }
  }, [open, options.length])

  return <>
    <button type="button" ref={triggerRef} className={`bench-column-filter-trigger${value ? ' is-active' : ''}`}
      role="combobox" aria-label={`筛选${fullLabel}${value && selected ? `：${selected.label}` : ''}`}
      title={value && selected ? `当前筛选：${selected.label}` : `筛选${fullLabel}`}
      aria-haspopup="listbox" aria-expanded={open} aria-controls={listId}
      aria-activedescendant={open && options[activeIndex] ? `${listId}-opt-${activeIndex}` : undefined}
      onClick={() => { if (open) close(); else show() }}
      onKeyDown={event => {
        if (event.key === 'ArrowDown') {
          event.preventDefault()
          if (!open) show()
          else move(1)
        } else if (event.key === 'ArrowUp') {
          event.preventDefault()
          if (!open) show()
          else move(-1)
        } else if ((event.key === 'Enter' || event.key === ' ') && open) {
          event.preventDefault()
          pick(options[activeIndex])
        } else if (event.key === 'Escape' && open) {
          event.preventDefault()
          close()
        } else if (event.key === 'Tab') {
          close()
        }
      }}>
      <span>{label}</span>
      <span className="bench-column-filter-chevron" aria-hidden="true" />
    </button>
    {open && createPortal(<div ref={menuRef} id={listId} role="listbox" aria-label={`筛选${fullLabel}`}
      className="bench-column-filter-menu library-reader-theme-dialog is-reader-theme-standard"
      style={place
        ? { left: place.left, top: place.top, maxHeight: place.maxHeight }
        : { left: 0, top: 0, maxHeight: 280, visibility: 'hidden' }}>
      {options.map((option, index) => <div key={option.value || 'all'} role="option"
        id={`${listId}-opt-${index}`} data-index={index} aria-selected={option.value === value}
        className={`bench-column-filter-option${index === activeIndex ? ' is-active' : ''}`}
        onPointerDown={event => event.preventDefault()} onMouseEnter={() => setActive(index)}
        onClick={() => pick(option)}>
        <span className="bench-column-filter-option-label">{option.label}</span>
        <span className="bench-column-filter-option-count">{option.count}</span>
      </div>)}
    </div>, document.body)}
  </>
}

function deleteErrorMessage(error: unknown, fallback = '删除失败，请重试。'): string {
  if (typeof error === 'object' && error && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response
    const detail = response?.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
  }
  return error instanceof Error ? error.message : fallback
}

/** 成功与运行中的记录需要二次确认；失败记录可直接删除。 */
function BenchDeleteDialog({ run, busy, onClose, onConfirm }: {
  run: BenchRun
  busy: boolean
  onClose: () => void
  onConfirm: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const descriptionId = useId()
  const running = run.status === 'running'

  useLayoutEffect(() => {
    const node = dialog.current
    if (node && !node.open) node.showModal()
  }, [])

  return <dialog ref={dialog} className="bench-delete-dialog library-reader-theme-dialog is-reader-theme-standard"
    aria-labelledby={titleId} aria-describedby={descriptionId}
    onCancel={event => { if (busy) event.preventDefault() }}
    onClose={() => { if (!busy) onClose() }}>
    <h2 id={titleId}>{running ? '确认终止并删除' : '确认删除成功记录'}</h2>
    <p id={descriptionId}>将删除运行 <code>{run.id}</code>（{runHarnessLabel(run)} · {runModelLabel(run)}）。</p>
    <p>运行目录、公开预览、索引及打包副本会一并清理，删除后不可恢复。</p>
    {running && <p className="bench-delete-dialog-note">该运行仍在执行，确认后将先终止其进程。</p>}
    <div className="bench-delete-actions">
      <button type="button" className="bench-action" disabled={busy} autoFocus
        onClick={() => dialog.current?.close()}>取消</button>
      <button type="button" className="bench-action is-danger" disabled={busy} onClick={onConfirm}>
        {busy ? '正在删除…' : running ? '终止并删除' : '永久删除'}
      </button>
    </div>
  </dialog>
}

/** 运行清单：分页紧贴表格内容，底部提交配置固定在面板下方。 */
export function BenchRunsView({ task, runs, catalog, version, loadError, runHref, onStartRun, onDeleteRun,
  onSetFavorite, onOpenRun }: {
  task: BenchTask
  runs: readonly BenchRun[]
  catalog?: BenchCatalog
  version?: BenchTaskVersion
  loadError: string
  runHref: (id: string) => string
  onStartRun: (draft: BenchRunDraft) => Promise<BenchRun>
  onDeleteRun: (id: string, confirmed: boolean) => Promise<void>
  onSetFavorite: (id: string, favorite: boolean) => Promise<void>
  onOpenRun: (id: string) => void
}) {
  const [page, setPage] = useState(() => readBenchTaskView(task.id).runs?.page ?? 1)
  const [filters, setFilters] = useState<RunFilters>(() => readBenchTaskView(task.id).runs?.filters ?? DEFAULT_RUN_FILTERS)
  const [viewMode, setViewMode] = useState<BenchRunsViewMode>(() => readBenchTaskView(task.id).runs?.view ?? 'matrix')
  const [runMenu, setRunMenu] = useState<{ runId: string; x: number; y: number } | null>(null)
  const [pendingDelete, setPendingDelete] = useState<BenchRun | null>(null)
  const [deletingId, setDeletingId] = useState('')
  const [favoriteBusyIds, setFavoriteBusyIds] = useState(() => new Set<string>())
  const [deleteError, setDeleteError] = useState('')
  const [pageSize, setPageSize] = useState(RUNS_PAGE_SIZE_FALLBACK)
  const deletingRef = useRef(false)
  const viewRef = useRef<HTMLDivElement>(null)
  const composeRef = useRef<HTMLDivElement>(null)
  const tableRef = useRef<HTMLTableElement>(null)
  const currentYear = String(new Date().getFullYear())
  const taskRuns = runs.filter(run => run.taskId === task.id)
  const favoriteCount = taskRuns.filter(run => run.favorite).length
  const filteredRuns = taskRuns.filter(run => {
    const values = runFilterValues(run)
    return RUN_FILTER_KEYS.every(key => !filters[key] || values[key] === filters[key])
  })
  const pageCount = Math.max(1, Math.ceil(filteredRuns.length / pageSize))
  const pageIndex = Math.min(page, pageCount)
  const pageRuns = filteredRuns.slice((pageIndex - 1) * pageSize, pageIndex * pageSize)

  useLayoutEffect(() => {
    const view = viewRef.current
    if (!view || viewMode !== 'records') return
    let frame = 0
    const measure = () => {
      const next = measureRunsPageSize(view, composeRef.current, tableRef.current, filteredRuns.length)
      setPageSize(current => current === next ? current : next)
    }
    measure()
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(measure)
    })
    observer.observe(view)
    if (composeRef.current) observer.observe(composeRef.current)
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
    }
  }, [filteredRuns.length, viewMode])

  useEffect(() => {
    writeBenchTaskView(task.id, { runs: { filters, page: pageIndex, view: viewMode } })
  }, [task.id, filters, pageIndex, viewMode])

  useEffect(() => {
    if (!runMenu) return
    const close = () => setRunMenu(null)
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }
    window.addEventListener('click', close)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('keydown', onKey)
    }
  }, [runMenu])

  function clearFilters() {
    setFilters(EMPTY_RUN_FILTERS)
    setPage(1)
  }

  function setFilter(key: RunFilterKey, value: string) {
    setFilters(current => current[key] === value ? current : { ...current, [key]: value })
    setPage(1)
  }

  function openRunMenu(event: React.MouseEvent, run: BenchRun) {
    event.preventDefault()
    event.stopPropagation()
    setRunMenu({
      runId: run.id,
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - 120)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - 48)),
    })
  }

  async function removeRun(run: BenchRun, confirmed: boolean): Promise<boolean> {
    if (deletingRef.current) return false
    deletingRef.current = true
    setDeletingId(run.id)
    setDeleteError('')
    try {
      await onDeleteRun(run.id, confirmed)
      return true
    } catch (error) {
      setDeleteError(deleteErrorMessage(error))
      return false
    } finally {
      deletingRef.current = false
      setDeletingId('')
    }
  }

  async function toggleFavorite(run: BenchRun) {
    if (favoriteBusyIds.has(run.id)) return
    setFavoriteBusyIds(current => new Set(current).add(run.id))
    setDeleteError('')
    try {
      await onSetFavorite(run.id, !run.favorite)
    } catch (error) {
      setDeleteError(deleteErrorMessage(error, '收藏状态保存失败，请重试。'))
    } finally {
      setFavoriteBusyIds(current => {
        const next = new Set(current)
        next.delete(run.id)
        return next
      })
    }
  }

  function requestDelete(run: BenchRun) {
    setRunMenu(null)
    if (run.status === 'failed') {
      void removeRun(run, false)
      return
    }
    setPendingDelete(run)
  }

  async function confirmDelete() {
    if (!pendingDelete) return
    await removeRun(pendingDelete, true)
    setPendingDelete(null)
  }

  const menuRun = runMenu ? taskRuns.find(run => run.id === runMenu.runId) : undefined

  return <div ref={viewRef} className="bench-runs-view">
    <div className="bench-runs-body">
      <div className="bench-runs-viewbar">
        <div className="bench-view-tabs" role="tablist" aria-label="运行视图">
          <button type="button" role="tab" aria-selected={viewMode === 'matrix'}
            className={`bench-view-tab${viewMode === 'matrix' ? ' is-active' : ''}`}
            onClick={() => setViewMode('matrix')}>模型 × Harness</button>
          <button type="button" role="tab" aria-selected={viewMode === 'records'}
            className={`bench-view-tab${viewMode === 'records' ? ' is-active' : ''}`}
            onClick={() => setViewMode('records')}>运行明细</button>
        </div>
      </div>
      {deleteError && <div className="bench-runs-delete-error" role="alert">
        <span>{deleteError}</span>
        <button type="button" className="bench-link" onClick={() => setDeleteError('')}>关闭</button>
      </div>}
      {taskRuns.length === 0
        ? <p className="bench-muted bench-runs-empty">还没有运行记录。</p>
        : viewMode === 'matrix'
          ? <BenchMatrixView runs={taskRuns} runHref={run => runHref(run.id)} onOpenRun={onOpenRun}
              onSetFavorite={onSetFavorite} embedded />
          : <div className="bench-runs-sheet">
          <div className="bench-runs-table-wrap">
            <table ref={tableRef} className="bench-runs-table">
              <thead><tr>
                <th className="bench-runs-fav">
                  <button type="button"
                    className={`bench-fav-filter${filters.favorite ? ' is-active' : ''}`}
                    aria-pressed={Boolean(filters.favorite)}
                    aria-label={filters.favorite ? '取消只看收藏' : `只看收藏（${favoriteCount}）`}
                    title={filters.favorite ? '取消只看收藏' : `只看收藏（${favoriteCount}）`}
                    onClick={() => setFilter('favorite', filters.favorite ? '' : '1')}>
                    <span aria-hidden="true">{filters.favorite ? '★' : '☆'}</span>
                  </button>
                </th>
                <th title="提交时间" aria-label="提交时间">时间</th>
                <th className="bench-runs-version"><BenchColumnFilter label="版本" fullLabel="题目版本" value={filters.version}
                  options={buildRunFilterOptions(taskRuns, 'version')}
                  onChange={value => setFilter('version', value)} /></th>
                <th className="bench-runs-duration" title="时长（分钟）" aria-label="时长（分钟）">时长</th>
                <th><BenchColumnFilter label="Harness" value={filters.harness}
                  options={buildRunFilterOptions(taskRuns, 'harness')}
                  onChange={value => setFilter('harness', value)} /></th>
                <th><BenchColumnFilter label="供应" value={filters.provider}
                  options={buildRunFilterOptions(taskRuns, 'provider')}
                  onChange={value => setFilter('provider', value)} /></th>
                <th><BenchColumnFilter label="模型" value={filters.model}
                  options={buildRunFilterOptions(taskRuns, 'model')}
                  onChange={value => setFilter('model', value)} /></th>
                <th><BenchColumnFilter label="强度" fullLabel="推理强度" value={filters.effort}
                  options={buildRunFilterOptions(taskRuns, 'effort')}
                  onChange={value => setFilter('effort', value)} /></th>
                <th><BenchColumnFilter label="状态" value={filters.status}
                  options={buildRunFilterOptions(taskRuns, 'status')}
                  onChange={value => setFilter('status', value)} /></th>
              </tr></thead>
              <tbody>{filteredRuns.length === 0
                ? <tr className="bench-runs-empty-row">
                  <td colSpan={9} className="bench-runs-empty-cell">
                    没有符合筛选条件的运行记录。
                    <button type="button" className="bench-link" onClick={clearFilters}>清除筛选</button>
                  </td>
                </tr>
                : pageRuns.map(run => {
                const harness = runHarnessLabel(run)
                const provider = runProviderLabel(run)
                const model = runModelLabel(run)
                const effort = run.effort?.trim() || '默认'
                const taskVersion = runTaskVersionLabel(run)
                const failureReason = run.status === 'failed' ? runFailureReason(run) : ''
                const started = formatStartTime(run.startedAt)
                const [startedDate = '', startedClock = ''] = started.split(' ')
                const compactDate = startedDate.replace(/^\d{4}-/, '')
                const yearPart = compactDate === startedDate ? '' : startedDate.slice(0, startedDate.length - compactDate.length)
                const startedYear = yearPart.slice(0, 4) === currentYear ? '' : yearPart
                return <tr key={run.id}
                  onClick={event => activateRunRow(event, run.id, runHref(run.id), onOpenRun)}
                  onAuxClick={event => activateRunRowAux(event, runHref(run.id))}
                  onContextMenu={event => openRunMenu(event, run)}>
                  <td className="bench-runs-fav">
                    <button type="button"
                      className={`bench-fav-toggle${run.favorite ? ' is-active' : ''}`}
                      aria-pressed={Boolean(run.favorite)}
                      aria-label={run.favorite ? `取消收藏 ${started || run.id}` : `收藏 ${started || run.id}`}
                      title={run.favorite ? '取消收藏' : '收藏'}
                      disabled={favoriteBusyIds.has(run.id)}
                      onClick={event => {
                        event.preventDefault()
                        event.stopPropagation()
                        void toggleFavorite(run)
                      }}>
                      <span aria-hidden="true">{run.favorite ? '★' : '☆'}</span>
                    </button>
                  </td>
                  <td>
                    <a className="bench-runs-open" href={runHref(run.id)} target="_self"
                      title={failureReason || undefined}
                      aria-label={started ? `查看 ${started} 的运行效果` : '查看运行效果'}
                      onClick={event => activateRunLink(event, run.id, onOpenRun)}>
                      <time dateTime={run.startedAt || undefined} title={started || undefined}>
                        {startedYear && <span className="bench-runs-time-year">{startedYear}</span>}
                        {compactDate && <span className="bench-runs-time-date">{compactDate} </span>}
                        {startedClock}
                      </time>
                    </a>
                  </td>
              <td className="bench-runs-version"><code className="bench-run-version-code">
                    {taskVersion}
                  </code></td>
                  <td className="bench-runs-duration">{formatDurationMinutes(run.durationMs)}</td>
                  <td><span className="bench-runs-cell" title={harness}>{harness}</span></td>
                  <td><span className="bench-runs-cell" title={provider}>{provider}</span></td>
                  <td><span className="bench-runs-cell" title={model}>{model}</span></td>
                  <td><span className="bench-runs-cell" title={effort}>{effort}</span></td>
                  <td>
                    <span className={`bench-runs-status is-${run.status}`} title={failureReason || undefined}>
                      <span className={`bench-status-dot is-${run.status}`} aria-hidden="true" />
                      <span className="bench-runs-status-label">{runStatusLabel[run.status]}</span>
                      {failureReason && <span className="bench-runs-reason-text">{failureReason}</span>}
                    </span>
                  </td>
                </tr>
              })}</tbody>
            </table>
          </div>
          {pageCount > 1 && <nav className="bench-runs-pager" aria-label="运行记录分页">
            <button type="button" className="bench-action" disabled={pageIndex === 1}
              onClick={() => setPage(pageIndex - 1)}>上一页</button>
            <span>第 {pageIndex} / {pageCount} 页</span>
            <button type="button" className="bench-action" disabled={pageIndex === pageCount}
              onClick={() => setPage(pageIndex + 1)}>下一页</button>
          </nav>}
        </div>}
    </div>
    <div ref={composeRef} className="bench-run-compose">
      {catalog
        ? <BenchRunEditor catalog={catalog} taskId={task.id} seed={taskRuns[0]} version={version}
          onRun={async draft => {
            await onStartRun(draft)
            clearFilters()
            setPage(1)
          }} />
        : <p className="bench-form-note">{loadError || '正在读取 Harness 与供应目录…'}</p>}
    </div>
    {runMenu && menuRun && createPortal(<div className="bench-run-context-menu library-reader-theme-dialog is-reader-theme-standard"
      role="menu" aria-label="运行记录操作" style={{ left: runMenu.x, top: runMenu.y }}
      onClick={event => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
      <button type="button" role="menuitem" className="bench-run-context-menu-item is-danger"
        disabled={deletingId === menuRun.id}
        onClick={() => requestDelete(menuRun)}>
        {deletingId === menuRun.id ? '正在删除…' : '删除'}
      </button>
    </div>, document.body)}
    {pendingDelete && <BenchDeleteDialog run={pendingDelete} busy={deletingId === pendingDelete.id}
      onClose={() => setPendingDelete(null)} onConfirm={() => { void confirmDelete() }} />}
  </div>
}


function runHarnessBaseLabel(run: BenchRun): string {
  const alias = harnessAlias[run.harnessLabel ?? '']
  return alias || run.harnessLabel || harnessById(run.harnessId)?.name || run.harnessId || '—'
}

/** 旧归档用 codex-cli 记录同一套 Codex harness，矩阵中合并为一列。 */
function matrixHarnessGroup(run: BenchRun): { id: string; label: string } {
  if (run.harnessId === 'codex' || run.harnessId === 'codex-cli') return { id: 'codex', label: 'Codex' }
  if (run.harnessId === 'claude-code') return { id: 'claude-code', label: 'Claude Code' }
  const label = runHarnessBaseLabel(run)
  return { id: run.harnessId || label, label }
}

/** 模型 × Harness 交叉表：行是模型、列是 harness，单元格列出该组合下的运行记录并省略推理强度。 */
function BenchMatrixContent({ runs, runHref, onOpenRun, onSetFavorite }: {
  runs: readonly BenchRun[]
  runHref: (run: BenchRun) => string
  onOpenRun: (id: string) => void
  onSetFavorite?: (id: string, favorite: boolean) => Promise<void>
}) {
  const [successOnly, setSuccessOnly] = useState(true)
  const [favoriteOnly, setFavoriteOnly] = useState(false)
  const [busyIds, setBusyIds] = useState(() => new Set<string>())
  const [error, setError] = useState('')

  const visibleRuns = useMemo(() => runs.filter(run => (!successOnly || run.status === 'success')
    && (!favoriteOnly || run.favorite)), [runs, successOnly, favoriteOnly])

  const harnesses = useMemo(() => {
    const map = new Map<string, { id: string; label: string; versions: Set<string> }>()
    for (const run of visibleRuns) {
      const group = matrixHarnessGroup(run)
      const entry = map.get(group.id) ?? { id: group.id, label: group.label, versions: new Set<string>() }
      if (run.harnessVersion) entry.versions.add(run.harnessVersion)
      map.set(group.id, entry)
    }
    return [...map.values()].sort((left, right) => left.label.localeCompare(right.label, 'zh-CN', { numeric: true }))
  }, [visibleRuns])

  const models = useMemo(() => [...new Set(visibleRuns.map(run => runModelLabel(run)))]
    .sort((left, right) => left.localeCompare(right, 'zh-CN', { numeric: true })), [visibleRuns])

  const cells = useMemo(() => {
    const map = new Map<string, BenchRun[]>()
    for (const run of visibleRuns) {
      const key = `${matrixHarnessGroup(run).id}\u0000${runModelLabel(run)}`
      const rows = map.get(key)
      if (rows) rows.push(run)
      else map.set(key, [run])
    }
    for (const rows of map.values()) rows.sort((left, right) => String(right.startedAt).localeCompare(String(left.startedAt)))
    return map
  }, [visibleRuns])

  async function toggleFavorite(run: BenchRun) {
    if (!onSetFavorite || busyIds.has(run.id)) return
    setBusyIds(current => new Set(current).add(run.id))
    setError('')
    try {
      await onSetFavorite(run.id, !run.favorite)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '收藏状态保存失败，请重试。')
    } finally {
      setBusyIds(current => {
        const next = new Set(current)
        next.delete(run.id)
        return next
      })
    }
  }

  const emptyText = favoriteOnly ? '还没有符合筛选条件的收藏记录。'
    : successOnly ? '还没有成功的运行记录。' : '还没有运行记录。'

  return <div className="bench-matrix-content">
    <div className="bench-matrix-toolbar">
      <span className="bench-matrix-count">{visibleRuns.length} 条记录</span>
      <div className="bench-matrix-actions">
        <button type="button" className="bench-matrix-option" aria-pressed={successOnly}
          onClick={() => setSuccessOnly(current => !current)}>仅成功</button>
        <button type="button" className={`bench-matrix-option${favoriteOnly ? ' is-active' : ''}`}
          aria-pressed={favoriteOnly} onClick={() => setFavoriteOnly(current => !current)}>
          <span aria-hidden="true">{favoriteOnly ? '★' : '☆'}</span>只看收藏
        </button>
      </div>
    </div>
    {error && <p className="bench-form-message is-error bench-matrix-error" role="alert">{error}</p>}
    <div className="bench-matrix-scroll">
      {!visibleRuns.length
        ? <p className="bench-muted bench-matrix-empty-note">{emptyText}</p>
        : <table className="bench-matrix">
          <thead><tr>
            <th className="bench-matrix-corner" scope="col">模型 \ Harness</th>
            {harnesses.map(harness => <th key={harness.id} scope="col">
              <span>{harness.label}</span>
              {harness.versions.size > 0 && <small>{[...harness.versions].sort().join(' / ')}</small>}
            </th>)}
          </tr></thead>
          <tbody>{models.map(model => <tr key={model}>
            <th scope="row"><span>{model}</span></th>
            {harnesses.map(harness => {
              const cellRuns = cells.get(`${harness.id}\u0000${model}`) ?? []
              return <td key={harness.id} className="bench-matrix-cell">
                {cellRuns.length
                  ? <div className="bench-matrix-runs">{cellRuns.map(run => {
                    const started = formatStartTime(run.startedAt)
                    const status = runStatusLabel[run.status]
                    const reason = run.status === 'failed' ? runFailureReason(run) : ''
                    const provider = runProviderLabel(run)
                    const version = runTaskVersionLabel(run)
                    return <div key={run.id} className="bench-matrix-run-row">
                      {onSetFavorite && <button type="button"
                        className={`bench-fav-toggle bench-matrix-fav${run.favorite ? ' is-active' : ''}`}
                        aria-pressed={Boolean(run.favorite)}
                        aria-label={`${run.favorite ? '取消收藏' : '收藏'}${started ? ` ${started}` : ''} 的 ${provider} 运行`}
                        title={run.favorite ? '取消收藏' : '收藏'}
                        disabled={busyIds.has(run.id)}
                        onClick={() => { void toggleFavorite(run) }}>
                        <span aria-hidden="true">{run.favorite ? '★' : '☆'}</span>
                      </button>}
                      <a className="bench-matrix-run" href={runHref(run)} target="_self"
                        title={[started && `开始 ${started}`, provider, version, status, reason]
                          .filter(Boolean).join(' · ')}
                        aria-label={`查看${started ? ` ${started}` : '该次'} ${provider} 的运行效果（${status}）`}
                        onClick={event => activateRunLink(event, run.id, onOpenRun)}>
                        <span className="bench-matrix-run-main">
                          <span className={`bench-status-dot is-${run.status}`} aria-hidden="true" />
                          <span className="bench-matrix-run-provider">{provider}</span>
                          {run.status !== 'success' && <span className={`bench-matrix-run-status is-${run.status}`}>{status}</span>}
                        </span>
                        <span className="bench-matrix-run-meta">
                          <span className="bench-matrix-run-version">{version}</span>
                          <span className="bench-matrix-run-duration">{formatDuration(run.durationMs)}</span>
                        </span>
                      </a>
                    </div>
                  })}</div>
                  : <span className="bench-matrix-empty" aria-label="无记录">—</span>}
              </td>
            })}
          </tr>)}</tbody>
        </table>}
    </div>
  </div>
}

/** 模型 × Harness 交叉表，行是模型、列是 harness。 */
export function BenchMatrixView({ runs, runHref, onOpenRun, onSetFavorite, embedded = false }: {
  runs: readonly BenchRun[]
  runHref: (run: BenchRun) => string
  onOpenRun: (id: string) => void
  onSetFavorite?: (id: string, favorite: boolean) => Promise<void>
  embedded?: boolean
}) {
  if (embedded) {
    return <div className="bench-runs-sheet bench-matrix-sheet">
      <BenchMatrixContent runs={runs} runHref={runHref} onOpenRun={onOpenRun} onSetFavorite={onSetFavorite} />
    </div>
  }
  return <div className="bench-doc-scroll">
    <article className="bench-doc bench-matrix-doc">
      <header className="bench-doc-head">
        <h1>模型 × Harness</h1>
        <p className="bench-muted">行是模型，列是 harness；单元格列出该组合下的不同供应与多次运行，省略推理强度。</p>
      </header>
      <BenchMatrixContent runs={runs} runHref={runHref} onOpenRun={onOpenRun} onSetFavorite={onSetFavorite} />
      <section>
        <h2>说明</h2>
        <p className="bench-muted">同一次比较应固定任务、素材与预算，只替换模型或 harness 其中一条轴；两条轴同时变化时无法判断差异来自哪一端。</p>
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
    {run.status !== 'success' && runFailureReason(run) && <p className="bench-preview-notes">{runFailureReason(run)}</p>}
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
          <p>{runFailureReason(failed) || '运行未完成，保留失败现场。'}</p>
        </div>}
        {selectedRun && <p className="bench-muted">当前选中的运行：{selectedRun.id}（{runStatusLabel[selectedRun.status]}）</p>}
      </section>
    </article>
  </div>
}

export function BenchMissingView({ message, title = '内容不可用' }: { message: string; title?: string }) {
  return <div className="bench-empty"><h2>{title}</h2><p>{message}</p></div>
}
