import React, { useEffect, useRef, useState } from 'react'
import type { RunStep } from '@lingnet/chat/transcript'
import { formatDuration } from '@lingnet/chat/time'
import { toolDetail, toolSummary, toolVerb } from '@lingnet/chat/toolSummary'
import './lingnetExecutionStep.css'

type Tool = Extract<RunStep, { kind: 'tool' }>
type Thinking = Extract<RunStep, { kind: 'thinking' }>
type ReadOutput = () => Promise<string>

const nouns: Record<string, [string, string]> = {
  Bash: ['运行', '条命令'], Read: ['读取', '个文件'], Write: ['写入', '个文件'], Edit: ['编辑', '个文件'],
  MultiEdit: ['编辑', '个文件'], NotebookEdit: ['编辑', '个文件'], Grep: ['搜索', '次'], Glob: ['搜索', '次'],
  WebFetch: ['获取', '个网页'], WebSearch: ['搜索网页', '次'],
}

function groupSummary(steps: RunStep[]) {
  const counts = new Map<string, number>()
  let failed = 0
  for (const step of steps) {
    if (step.kind !== 'tool') continue
    const [verb, unit] = Object.prototype.hasOwnProperty.call(nouns, step.name) ? nouns[step.name]! : ['调用', '次工具']
    const key = `${verb}\u0000${unit}`
    counts.set(key, (counts.get(key) ?? 0) + 1)
    if (step.result?.is_error) failed++
  }
  const parts = Array.from(counts, ([key, count]) => {
    const [verb, unit] = key.split('\u0000')
    return `${verb} ${count} ${unit}`
  })
  return `已${parts.join('、')}${failed ? `（${failed} 次失败）` : ''}`
}

function Chevron({ open }: { open: boolean }) {
  return <svg className="execution-chevron" viewBox="0 0 16 16" aria-hidden="true">
    <path d="m4.5 6.25 3.5 3.5 3.5-3.5" transform={open ? undefined : 'rotate(-90 8 8)'} />
  </svg>
}

const paths: Record<string, string> = {
  terminal: 'M3 4h18v16H3zM7 9l3 3-3 3M13 15h4', file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  edit: 'M4 20h4L19 9l-4-4L4 16zM13 7l4 4', search: 'M11 4a7 7 0 1 1 0 14 7 7 0 0 1 0-14zM16 16l4 4',
  globe: 'M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18',
  list: 'M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1', agent: 'M12 4a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM4 20c1-4 4-6 8-6s7 2 8 6',
  link: 'M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1',
  steps: 'M4 6h7M4 12h11M4 18h7M17 4l3 2-3 2M19 16l-3 2 3 2', tool: 'M14 6a4 4 0 0 0 5 5l-9 9-3-3 9-9a4 4 0 0 0-2-2z',
}
const shapes: Record<string, string> = {
  Bash: 'terminal', Read: 'file', Write: 'edit', Edit: 'edit', MultiEdit: 'edit', NotebookEdit: 'edit',
  Grep: 'search', Glob: 'search', WebSearch: 'globe', WebFetch: 'globe', Task: 'agent', Agent: 'agent', TodoWrite: 'list', steps: 'steps',
}

function ToolIcon({ name }: { name: string }) {
  const shape = name.startsWith('mcp__') ? 'link' : Object.prototype.hasOwnProperty.call(shapes, name) ? shapes[name]! : 'tool'
  return <svg className="execution-tool-icon" viewBox="0 0 24 24" aria-hidden="true"><path d={paths[shape]} /></svg>
}

function ThinkingBlock({ step, showLive }: { step: Thinking; showLive: boolean }) {
  const live = showLive && !!step.live
  const [open, setOpen] = useState(live)
  const [now, setNow] = useState(Date.now)
  const wasLive = useRef(live)
  useEffect(() => {
    if (wasLive.current && !live) setOpen(false)
    wasLive.current = live
    if (!live) return
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [live])
  const label = live ? `思考中${step.startedAt ? ` ${formatDuration(now - step.startedAt)}` : ''}` : '已思考'
  return <div className="lingnet-thinking" data-live={live}>
    <button type="button" className="execution-heading" aria-expanded={open} onClick={() => setOpen(value => !value)}>
      <span>{label}</span><Chevron open={open} />
    </button>
    {open && <div className="execution-thought">{step.text}</div>}
  </div>
}

function ToolCard({ step, running, signal }: { step: Tool; running: boolean; signal: AbortSignal }) {
  const { name, input, result } = step
  const [open, setOpen] = useState(false)
  const [full, setFull] = useState<{ read: ReadOutput; text: string }>()
  const [loading, setLoading] = useState(false)
  const cache = useRef<{ read: ReadOutput; request: Promise<string> } | undefined>(undefined)
  const read = result?.more
  useEffect(() => {
    if (!open || !read || signal.aborted) return
    let request = cache.current?.read === read ? cache.current.request : undefined
    if (!request) {
      request = Promise.resolve().then(() => { signal.throwIfAborted(); return read() })
      cache.current = { read, request }
      void request.catch(() => { if (cache.current?.request === request) cache.current = undefined })
    }
    let active = true
    setLoading(true)
    void request.then(text => {
      if (active && !signal.aborted) setFull({ read, text })
    }, error => {
      if (active && !signal.aborted) console.warn('取回完整输出失败', error)
    }).finally(() => { if (active && !signal.aborted) setLoading(false) })
    return () => { active = false }
  }, [open, read, signal])

  const summary = toolSummary(name, input)
  const state = result ? (result.is_error ? 'error' : 'ok') : running ? 'running' : 'idle'
  const verb = toolVerb(name)
  const action = state === 'error' ? `${verb}失败` : state === 'running' ? `正在${verb}` : state === 'ok' ? `${verb}完成` : `${verb}状态待确认`
  const output = full && full.read === read ? full.text : result?.truncated
    ? `${result.content}\n…（共 ${result.truncated} 字，${loading ? '正在取回全文' : '全文没取回，只显示开头'}）`
    : result?.content
  return <div className="lingnet-execution-tool" data-state={state}>
    <button type="button" className="execution-heading" title={summary} aria-expanded={open} onClick={() => setOpen(value => !value)}>
      <ToolIcon name={name} /><span className="execution-action">{action}</span><span className="execution-summary">{summary}</span>
      <Chevron open={open} />
    </button>
    {open && <div className="execution-details">
      <pre>{toolDetail(name, input)}</pre>
      {result && <pre className="execution-output">{output || '（无输出）'}</pre>}
    </div>}
  </div>
}

function ExecutionGroup({ steps, signal }: { steps: RunStep[]; signal: AbortSignal }) {
  const [open, setOpen] = useState(false)
  return <div className="lingnet-execution-group">
    <button type="button" className="execution-heading" aria-expanded={open} onClick={() => setOpen(value => !value)}>
      <ToolIcon name="steps" /><span>{groupSummary(steps)}</span><Chevron open={open} />
    </button>
    {open && <div className="execution-steps">{steps.map(step => step.kind === 'tool'
      ? <ToolCard key={step.key} step={step} running={false} signal={signal} />
      : <ThinkingBlock key={step.key} step={step} showLive={false} />)}</div>}
  </div>
}

export default function LingnetExecutionStep({ step, steps, running, signal }: {
  step?: RunStep; steps?: RunStep[]; running: boolean; signal: AbortSignal
}) {
  if (steps) return <ExecutionGroup steps={steps} signal={signal} />
  if (step?.kind === 'tool') return <ToolCard key={step.key} step={step} running={running} signal={signal} />
  if (step?.kind === 'thinking') return <ThinkingBlock key={step.key} step={step} showLive />
  return null
}
