import React, { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { BenchCatalog, BenchCatalogHarness, BenchRunDraft } from './benchApi'
import type { BenchRun } from './benchData'

function catalogDraft(catalog: BenchCatalog, taskId: string): BenchRunDraft {
  const harness = catalog.harnesses.find(item => item.installed) ?? catalog.harnesses[0]
  const resource = harness?.resources.find(item => item.models.includes(harness.defaultModel)) ?? harness?.resources[0]
  const model = resource?.models.includes(harness?.defaultModel ?? '') ? harness?.defaultModel ?? '' : resource?.models[0] ?? ''
  return {
    taskId,
    harness: harness?.id ?? '',
    resource: resource?.id ?? '',
    model,
    effort: harness?.efforts[model]?.default ?? '',
  }
}

function draftFromRun(run: BenchRun, catalog: BenchCatalog, taskId: string): BenchRunDraft {
  const harness = catalog.harnesses.find(item => item.id === run.harnessId)
  if (!harness) return catalogDraft(catalog, taskId)
  const resources = harness.resources
  const preferred = run.resourceId ?? ''
  const resource = resources.find(item => item.id === preferred && item.models.includes(run.modelId))
    ?? resources.find(item => item.models.includes(run.modelId))
    ?? resources.find(item => item.id === preferred)
    ?? resources[0]
  const model = resource?.models.includes(run.modelId) ? run.modelId : resource?.models[0] ?? ''
  const effortLevels = harness.efforts[model]?.levels ?? []
  return {
    taskId,
    harness: harness.id,
    resource: resource?.id ?? '',
    model,
    effort: model === run.modelId && run.effort && effortLevels.includes(run.effort)
      ? run.effort
      : harness.efforts[model]?.default ?? '',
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
  const [dropUp, setDropUp] = useState(false)
  const [listMaxHeight, setListMaxHeight] = useState(260)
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
    setDropUp(false)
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

  useLayoutEffect(() => {
    if (!open) return
    function place() {
      const anchor = input.current?.getBoundingClientRect()
      if (!anchor) return
      const gap = 8
      const above = Math.max(0, anchor.top - gap)
      const below = Math.max(0, window.innerHeight - anchor.bottom - gap)
      const up = below < 220 && above > below
      setDropUp(up)
      setListMaxHeight(Math.max(96, Math.min(260, up ? above : below)))
    }
    place()
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [open])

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
          if (!open) show(false)
          else setActive(current => Math.max(0, current - 1))
        } else if (event.key === 'Enter' && open && visible[activeIndex]) {
          event.preventDefault()
          pick(visible[activeIndex])
        } else if (event.key === 'Escape') {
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
    {open && <div className={`bench-combobox-list${dropUp ? ' is-up' : ''}`} id={listId}
      role="listbox" ref={list} style={{ maxHeight: listMaxHeight }}>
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

/** One submission form. A run is an immutable snapshot; there is no Agent directory. */
export function BenchRunEditor({ catalog, taskId, seed, onRun }: {
  catalog: BenchCatalog
  taskId: string
  seed?: BenchRun
  onRun: (draft: BenchRunDraft) => Promise<void>
}) {
  const [draft, setDraft] = useState<BenchRunDraft>(() => seed
    ? draftFromRun(seed, catalog, taskId)
    : catalogDraft(catalog, taskId))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const harness = catalog.harnesses.find(item => item.id === draft.harness)
  const resource = harness?.resources.find(item => item.id === draft.resource)
  const effortLevels = harness?.efforts[draft.model]?.levels ?? []

  function update(patch: Partial<BenchRunDraft>) {
    setDraft(current => ({ ...current, ...patch }))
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

  async function submit() {
    if (!draft.harness || !draft.resource || !draft.model) {
      setError('请选择 Harness、供应和模型。')
      return
    }
    setBusy(true)
    setError('')
    try {
      await onRun(draft)
    } catch (reason) {
      setError(errorText(reason))
    } finally {
      setBusy(false)
    }
  }

  return <section className="bench-agent-form bench-run-inline" aria-label="运行配置">
    <div className="bench-agent-form-row">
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
          <option value="">默认（Harness）</option>
          {effortLevels.map(level => <option key={level} value={level}>{level}</option>)}
        </select>
      </label>}
    </div>
    <div className="bench-agent-form-actions">
      <button type="button" className="bench-action is-primary"
        disabled={busy || !draft.harness || !draft.resource || !draft.model}
        onClick={() => void submit()}>{busy ? '提交中…' : '提交新 Agent 运行'}</button>
    </div>
    {error && <p className="bench-form-message is-error" role="alert">{error}</p>}
  </section>
}
