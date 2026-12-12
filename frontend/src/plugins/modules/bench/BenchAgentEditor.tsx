import React, { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { BenchAgent, BenchAgentDraft, BenchCatalog, BenchCatalogHarness } from './benchApi'
import type { BenchRun } from './benchData'
import { formatDuration, formatStartTime, runStatusLabel } from './BenchPanels'

function defaultDraft(catalog: BenchCatalog, taskId: string): BenchAgentDraft {
  const harness = catalog.harnesses.find(item => item.installed) ?? catalog.harnesses[0]
  const resource = harness?.resources.find(item => item.models.includes(harness.defaultModel)) ?? harness?.resources[0]
  const model = resource?.models.includes(harness?.defaultModel ?? '') ? harness?.defaultModel ?? '' : resource?.models[0] ?? ''
  return {
    taskId,
    name: '',
    harness: harness?.id ?? '',
    resource: resource?.id ?? '',
    model,
    effort: harness?.efforts[model]?.default ?? '',
  }
}

function draftFromAgent(agent: BenchAgent, catalog: BenchCatalog): BenchAgentDraft {
  const harness = catalog.harnesses.find(item => item.id === agent.harness)
  // Lingnet may rebuild a supply under a new id. Keep an existing Agent usable
  // as long as its model is still offered by the same harness.
  const resources = harness?.resources ?? []
  const resource = resources.find(item => item.id === agent.resource && item.models.includes(agent.model))
    ?? resources.find(item => item.models.includes(agent.model))
    ?? resources.find(item => item.id === agent.resource)
    ?? resources[0]
  const model = resource?.models.includes(agent.model) ? agent.model : resource?.models[0] ?? ''
  return {
    taskId: agent.taskId,
    name: agent.name,
    harness: agent.harness,
    resource: resource?.id ?? agent.resource,
    model,
    effort: resource?.models.includes(agent.model) ? agent.effort : '',
  }
}

function errorText(error: unknown): string {
  if (typeof error === 'object' && error && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response
    const detail = response?.data?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
  }
  return error instanceof Error ? error.message : '操作失败，请重试。'
}

function harnessLabel(harness: BenchCatalogHarness): string {
  return harness.version ? `${harness.label} ${harness.version}` : harness.label
}

function defaultAgentName(label: string, taken: readonly string[]): string {
  const base = label.trim() || 'Agent'
  const used = new Set(taken.map(name => name.trim()).filter(Boolean))
  if (!used.has(base)) return base
  let index = 2
  while (used.has(`${base} ${index}`)) index += 1
  return `${base} ${index}`
}

const MODEL_LIST_LIMIT = 60

/** One editable control: shows the current model, opens all options on focus,
 * and filters the list while typing. Native selects cannot combine these. */
function BenchModelPicker({ value, options, disabled, onChange }: {
  value: string
  options: readonly string[]
  disabled: boolean
  onChange: (model: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [filtering, setFiltering] = useState(false)
  const [text, setText] = useState('')
  const [active, setActive] = useState(0)
  const listId = useId()
  const root = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)

  const query = filtering ? text.trim().toLocaleLowerCase() : ''
  const matched = useMemo(() => query
    ? options.filter(model => model.toLocaleLowerCase().includes(query))
    : [...options], [options, query])
  const visible = matched.slice(0, MODEL_LIST_LIMIT)
  const activeIndex = Math.min(active, Math.max(0, visible.length - 1))

  function show(selectText: boolean) {
    if (disabled) return
    setOpen(true)
    setFiltering(false)
    setText(value)
    setActive(Math.max(0, options.indexOf(value)))
    if (selectText) requestAnimationFrame(() => input.current?.select())
  }

  function close() {
    setOpen(false)
    setFiltering(false)
    setText('')
  }

  function pick(model: string) {
    onChange(model)
    close()
  }

  useEffect(() => {
    if (!open) return
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) close()
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  useEffect(() => {
    if (!open) return
    list.current?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [open, activeIndex])

  return <div className="bench-combobox" ref={root}>
    <input ref={input} role="combobox" aria-label="模型" aria-expanded={open} aria-controls={listId}
      aria-autocomplete="list" autoComplete="off" spellCheck={false} disabled={disabled}
      value={open ? text : value} placeholder={disabled ? '没有可用模型' : '选择模型'}
      onFocus={() => show(true)} onClick={() => { if (!open) show(true) }}
      onChange={event => {
        setOpen(true)
        setFiltering(true)
        setText(event.target.value)
        setActive(0)
      }}
      onKeyDown={event => {
        if (event.key === 'ArrowDown') {
          event.preventDefault()
          if (!open) show(false)
          else setActive(current => Math.min(visible.length - 1, current + 1))
        } else if (event.key === 'ArrowUp') {
          event.preventDefault()
          setActive(current => Math.max(0, current - 1))
        } else if (event.key === 'Enter' && open && visible[activeIndex]) {
          event.preventDefault()
          pick(visible[activeIndex])
        } else if (event.key === 'Escape' && open) {
          event.preventDefault()
          close()
        } else if (event.key === 'Tab') {
          close()
        }
      }} />
    <button type="button" className="bench-combobox-toggle" tabIndex={-1} aria-label={open ? '收起模型列表' : '展开模型列表'}
      disabled={disabled} onMouseDown={event => event.preventDefault()}
      onClick={() => { if (open) close(); else show(true) }}>
      <span aria-hidden="true" />
    </button>
    {open && <div className="bench-combobox-list" id={listId} role="listbox" ref={list}>
      {visible.map((model, index) => <div key={model} role="option" data-index={index}
        aria-selected={model === value} className={`bench-combobox-option${index === activeIndex ? ' is-active' : ''}`}
        onMouseDown={event => event.preventDefault()} onMouseEnter={() => setActive(index)}
        onClick={() => pick(model)}>{model}</div>)}
      {!visible.length && <div className="bench-combobox-more">没有匹配的模型</div>}
      {matched.length > visible.length && <div className="bench-combobox-more">
        还有 {matched.length - visible.length} 个模型，继续输入筛选
      </div>}
    </div>}
  </div>
}

export function BenchAgentEditor({ agent, catalog, taskId, otherNames, runs, onOpenRun,
  onSave, onRun, onDelete }: {
  agent?: BenchAgent
  catalog: BenchCatalog
  taskId: string
  otherNames: readonly string[]
  runs: readonly BenchRun[]
  onOpenRun: (id: string) => void
  onSave: (draft: BenchAgentDraft, current?: BenchAgent) => Promise<BenchAgent>
  onRun: (agent: BenchAgent) => Promise<void>
  onDelete: (agent: BenchAgent) => Promise<void>
}) {
  const [draft, setDraft] = useState<BenchAgentDraft>(() => agent
    ? draftFromAgent(agent, catalog)
    : defaultDraft(catalog, taskId))
  const [currentAgent, setCurrentAgent] = useState<BenchAgent | undefined>(agent)
  const [busy, setBusy] = useState<'save' | 'run' | 'delete' | ''>('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const harness = catalog.harnesses.find(item => item.id === draft.harness)
  const resource = harness?.resources.find(item => item.id === draft.resource)
  const effort = harness?.efforts[draft.model]
  const effortLevels = effort?.levels ?? []
  const fallbackName = defaultAgentName(harness?.label ?? '', otherNames)

  function update(patch: Partial<BenchAgentDraft>) {
    setDraft(current => ({ ...current, ...patch }))
    setMessage('')
    setError('')
  }

  function chooseHarness(id: string) {
    const next = catalog.harnesses.find(item => item.id === id)
    if (!next) return
    const nextResource = next.resources.find(item => item.models.includes(next.defaultModel)) ?? next.resources[0]
    const nextModel = nextResource?.models.includes(next.defaultModel) ? next.defaultModel : nextResource?.models[0] ?? ''
    update({
      harness: next.id,
      resource: nextResource?.id ?? '',
      model: nextModel,
      effort: next.efforts[nextModel]?.default ?? '',
    })
  }

  function chooseResource(id: string) {
    const next = harness?.resources.find(item => item.id === id)
    const nextModel = next && draft.model && next.models.includes(draft.model)
      ? draft.model
      : next?.models[0] ?? ''
    update({ resource: id, model: nextModel, effort: harness?.efforts[nextModel]?.default ?? '' })
  }

  function chooseModel(model: string) {
    update({ model, effort: harness?.efforts[model]?.default ?? '' })
  }

  async function save(): Promise<BenchAgent | undefined> {
    if (!draft.harness || !draft.resource || !draft.model) {
      setError('请选择 Harness、供应和模型。')
      return undefined
    }
    setBusy('save')
    setError('')
    setMessage('')
    try {
      const saved = await onSave({ ...draft, name: draft.name.trim() }, currentAgent)
      setCurrentAgent(saved)
      setMessage('已保存。')
      return saved
    } catch (reason) {
      setError(errorText(reason))
      return undefined
    } finally {
      setBusy('')
    }
  }

  async function run() {
    setBusy('run')
    setError('')
    setMessage('')
    try {
      const saved = await onSave({ ...draft, name: draft.name.trim() }, currentAgent)
      setCurrentAgent(saved)
      await onRun(saved)
      setMessage('运行已启动。完成后会在左侧“运行”里出现结果。')
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setBusy('')
    }
  }

  async function remove() {
    const displayName = currentAgent?.displayName || currentAgent?.name || fallbackName
    if (!currentAgent || !window.confirm(`删除 Agent“${displayName}”？`)) return
    setBusy('delete')
    setError('')
    try {
      await onDelete(currentAgent)
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setBusy('')
    }
  }

  return <div className="bench-doc-scroll">
    <article className="bench-doc bench-agent-doc">
      <section className="bench-agent-form">
        <div className="bench-agent-form-row">
          <label className="bench-field bench-agent-name">
            <span>昵称</span>
            <input value={draft.name} placeholder={fallbackName}
              onChange={event => update({ name: event.target.value })} />
          </label>
          <label className="bench-field bench-agent-harness">
            <span>Harness</span>
            <select value={draft.harness} onChange={event => chooseHarness(event.target.value)}>
              {catalog.harnesses.map(item => <option key={item.id} value={item.id}
                disabled={!item.installed}>{harnessLabel(item)}{item.installed ? '' : '（未安装）'}</option>)}
            </select>
          </label>
          <label className="bench-field bench-agent-supply">
            <span>供应</span>
            <select value={draft.resource} onChange={event => chooseResource(event.target.value)}
              disabled={!harness?.resources.length}>
              {(harness?.resources ?? []).map(item => <option key={item.id} value={item.id}>
                {item.label}
              </option>)}
            </select>
          </label>
          <div className="bench-field bench-agent-model">
            <span>模型</span>
            <BenchModelPicker value={draft.model} options={resource?.models ?? []}
              disabled={!resource || !resource.models.length} onChange={chooseModel} />
          </div>
          {effortLevels.length > 0 && <label className="bench-field bench-agent-effort">
            <span>推理强度</span>
            <select value={draft.effort} onChange={event => update({ effort: event.target.value })}>
              <option value="">默认（由 Harness 决定）</option>
              {effortLevels.map(level => <option key={level} value={level}>{level}</option>)}
            </select>
          </label>}
        </div>
        <div className="bench-agent-form-actions">
          <button type="button" className="bench-action is-primary" disabled={busy !== ''} onClick={() => void save()}>
            {busy === 'save' ? '保存中…' : '保存'}
          </button>
          <button type="button" className="bench-action" disabled={busy !== '' || !draft.harness || !draft.resource || !draft.model}
            onClick={() => void run()}>{busy === 'run' ? '启动中…' : '启动运行'}</button>
          {currentAgent && <button type="button" className="bench-action is-danger" disabled={busy !== ''}
            onClick={() => void remove()}>{busy === 'delete' ? '删除中…' : '删除'}</button>}
        </div>
      </section>
      {message && <p className="bench-form-message is-ok" role="status">{message}</p>}
      {error && <p className="bench-form-message is-error" role="alert">{error}</p>}
      {currentAgent && <section>
        <div className="bench-section-head"><h2>运行</h2></div>
        {runs.length ? <ul className="bench-agent-rows">
          {runs.map(run => {
            const started = formatStartTime(run.startedAt)
            const meta = [started && `开始 ${started}`, formatDuration(run.durationMs), runStatusLabel[run.status]]
              .filter(Boolean).join(' · ')
            return <li key={run.id}>
              <button type="button" className="bench-agent-row"
                title={[run.id, started && `开始 ${started}`].filter(Boolean).join(' · ')}
                onClick={() => onOpenRun(run.id)}>
                <span className="bench-agent-row-name">{run.id}</span>
                <span className="bench-agent-row-meta">{meta}</span>
              </button>
            </li>
          })}
        </ul> : <p className="bench-muted">还没有运行记录。</p>}
      </section>}
    </article>
  </div>
}
