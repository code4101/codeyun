import React, { useEffect, useRef, useState, type MouseEvent } from 'react'

const STATUS_LABELS = { todo: '待办', doing: '进行中', shelved: '搁置', merged: '并入', dropped: '不做', done: '完成' } as const
const CLOSED = new Set(['merged', 'dropped', 'done'])
type Todo = { status: keyof typeof STATUS_LABELS | 'paused'; device: string | null; nextTime: string | null; priority: number }
type Row = { id: string; title: string; todo: Todo; todoLog?: string[] }
type Edge = { source: string; target: string; label: string }

export interface TodoPanelProps {
  graphId: string
  readOnly: boolean
  request: (graphId: string, path: string, method?: string, body?: unknown) => Promise<unknown>
  href: (nodeId: string) => string
  onLocate: (nodeId: string) => void
}

const pad = (value: number) => String(Math.abs(value)).padStart(2, '0')

function when(value: string | null) {
  if (!value) return ''
  const date = new Date(value), now = new Date()
  const clock = `${pad(date.getHours())}:${pad(date.getMinutes())}`
  if (date.toDateString() === now.toDateString()) return clock
  const day = `${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${clock}`
  return date.getFullYear() === now.getFullYear() ? day : `${date.getFullYear()}/${day}`
}

function localInput(value: string | null) {
  if (!value) return ''
  const date = new Date(value)
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function isoWithOffset(local: string) {
  const offset = -new Date(local).getTimezoneOffset()
  return `${local}:00${offset >= 0 ? '+' : '-'}${pad(Math.trunc(offset / 60))}:${pad(offset % 60)}`
}

function displayError(reason: unknown) { return reason instanceof Error ? reason.message : String(reason) }

function TodoCheckTime({ value, onCommit, onLeave }: {
  value: string | null
  onCommit: (value: string | null) => void
  onLeave: () => void
}) {
  return <input type="datetime-local" className="todo-time" defaultValue={localInput(value)}
    autoFocus aria-label="下次检查" onBlur={onLeave} ref={input => {
      if (!input) return
      // React's change handler follows input events, including partial time edits.
      const commit = () => onCommit(input.value ? isoWithOffset(input.value) : null)
      input.addEventListener('change', commit)
      return () => input.removeEventListener('change', commit)
    }} />
}

/** Key each graph separately so a previous graph's pending result can't replace its rows or form state. */
export function TodoPanel(props: TodoPanelProps) {
  return props.graphId ? <GraphTodos key={props.graphId} {...props} /> : null
}

function GraphTodos({ graphId, readOnly, request, href, onLocate }: TodoPanelProps) {
  const [showClosed, setShowClosed] = useState(false)
  const [editing, setEditing] = useState('')
  const [data, setData] = useState<{ rows: Row[]; edges: Edge[] }>({ rows: [], edges: [] })
  const [error, setError] = useState('')
  const refresh = useRef<() => void>(() => {})

  useEffect(() => {
    let live = true
    let sequence = 0
    async function load() {
      const version = ++sequence
      try {
        const [list, graph] = await Promise.all([request(graphId, '/nodes?todo=1&limit=1000'), request(graphId, '/graph')]) as [
          { items: Row[] }, { nodes?: { id: string; todoLog?: string[] }[]; edges?: Edge[] },
        ]
        if (!live || version !== sequence) return
        const logs = new Map((graph.nodes ?? []).map(node => [node.id, node.todoLog]))
        setData({ rows: list.items.map(row => ({ ...row, todoLog: logs.get(row.id) ?? row.todoLog })), edges: graph.edges ?? [] })
        setError('')
      } catch (reason) {
        if (live && version === sequence) setError(displayError(reason))
      }
    }
    const refreshVisible = () => { if (document.visibilityState === 'visible') void load() }
    refresh.current = () => { void load() }
    void load()
    const timer = setInterval(refreshVisible, 60_000)
    document.addEventListener('visibilitychange', refreshVisible)
    return () => {
      live = false
      refresh.current = () => {}
      clearInterval(timer)
      document.removeEventListener('visibilitychange', refreshVisible)
    }
  }, [graphId, request])

  const { rows, edges } = data
  const byId = new Map(rows.map(row => [row.id, row]))
  const closedCount = rows.filter(row => CLOSED.has(row.todo.status)).length
  const visibleRows = rows.filter(row => showClosed || !CLOSED.has(row.todo.status)).sort((a, b) =>
    (a.todo.nextTime ?? '9999').localeCompare(b.todo.nextTime ?? '9999') || b.todo.priority - a.todo.priority)

  async function patch(row: Row, todo: Partial<Todo>) {
    if (readOnly) return
    try {
      await request(graphId, `/nodes/${encodeURIComponent(row.id)}`, 'PATCH', { todo })
      refresh.current()
    } catch (reason) {
      setError(displayError(reason))
    }
  }

  function locate(event: MouseEvent<HTMLAnchorElement>, id: string) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
    event.preventDefault()
    onLocate(id)
  }

  return <div className="todo-panel">
    {error && <p className="todo-error" role="alert">{error}</p>}
    {closedCount > 0 && <button type="button" className="todo-closed" aria-pressed={showClosed}
      title={showClosed ? '隐藏并入/不做/完成' : '显示并入/不做/完成'} onClick={() => setShowClosed(value => !value)}>
      {showClosed ? '−' : '+'} {closedCount}
    </button>}
    {visibleRows.map(row => {
      const blockers = row.todo.status === 'todo' ? edges.filter(edge => edge.target === row.id && edge.label.trim() === '前置')
        .map(edge => byId.get(edge.source)).filter((source): source is Row => !!source && source.todo.status !== 'done') : []
      return <div key={row.id} className="todo-row" title={(row.todoLog ?? []).slice(-5).join('\n')}>
        <span className="todo-dot" data-status={row.todo.status} />
        <a className="todo-title" href={href(row.id)} onClick={event => locate(event, row.id)}>{row.title || row.id.slice(0, 8)}</a>
        <span className="todo-device">{row.todo.device ?? ''}</span>
        <select className="todo-status" value={row.todo.status} disabled={readOnly} aria-label="状态"
          onChange={event => { void patch(row, { status: event.currentTarget.value as Todo['status'] }) }}>
          {Object.entries(STATUS_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        {!readOnly && editing === row.id
          ? <TodoCheckTime value={row.todo.nextTime} onLeave={() => setEditing('')}
            onCommit={nextTime => {
              setEditing('')
              void patch(row, { nextTime })
            }} />
          : <button type="button" className="todo-when" title={row.todo.nextTime ?? ''} aria-label="下次检查"
            disabled={readOnly} onClick={() => setEditing(row.id)}>{when(row.todo.nextTime)}</button>}
        {!!blockers.length && <small className="todo-blocked">← {blockers.map(source => source.title).join('、')}</small>}
      </div>
    })}
  </div>
}
