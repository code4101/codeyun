import React, { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { BenchCatalog, BenchCatalogHarness, BenchRunDraft, BenchTaskVersion } from './benchApi'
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

export interface BenchSelectOption {
  value: string
  label: string
  disabled?: boolean
}

/** 单选项下拉：列表锚定在控件下方，不遮挡正文，也不触发移动端原生模态选择器。 */
export function BenchSelect({ label, value, options, disabled, onChange }: {
  label: string
  value: string
  options: readonly BenchSelectOption[]
  disabled?: boolean
  onChange: (value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [dropUp, setDropUp] = useState(false)
  const [listMaxHeight, setListMaxHeight] = useState(260)
  const [shift, setShift] = useState(0)
  const listId = useId()
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const selectedIndex = options.findIndex(option => option.value === value)
  const selected = selectedIndex >= 0 ? options[selectedIndex] : options[0]
  const activeIndex = Math.min(active, Math.max(0, options.length - 1))

  function firstEnabled(start: number): number {
    for (let offset = 0; offset < options.length; offset += 1) {
      const index = (start + offset) % options.length
      if (!options[index]?.disabled) return index
    }
    return 0
  }

  function show() {
    if (disabled || !options.length) return
    setOpen(true)
    setActive(firstEnabled(Math.max(0, selectedIndex)))
  }

  function close() {
    setOpen(false)
    setDropUp(false)
    setShift(0)
  }

  function pick(option: BenchSelectOption | undefined) {
    if (!option || option.disabled) return
    onChange(option.value)
    close()
  }

  function move(delta: number) {
    if (!options.length) return
    let index = activeIndex
    for (let step = 0; step < options.length; step += 1) {
      index = (index + delta + options.length) % options.length
      if (!options[index]?.disabled) {
        setActive(index)
        return
      }
    }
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
      const anchor = trigger.current?.getBoundingClientRect()
      if (!anchor) return
      const gap = 8
      const above = Math.max(0, anchor.top - gap)
      const below = Math.max(0, window.innerHeight - anchor.bottom - gap)
      const up = below < 220 && above > below
      setDropUp(up)
      setListMaxHeight(Math.max(96, Math.min(260, up ? above : below)))
      const width = Math.max(list.current?.getBoundingClientRect().width ?? 0, anchor.width)
      const overflowLeft = 8 - (anchor.left - 0)
      const overflowRight = anchor.left + width - (window.innerWidth - 8)
      setShift(overflowRight > 0 ? -overflowRight : overflowLeft > 0 ? overflowLeft : 0)
    }
    place()
    window.addEventListener('resize', place)
    window.addEventListener('scroll', place, true)
    return () => {
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
    }
  }, [open, options.length])

  return <div className="bench-select" ref={root}>
    <button type="button" ref={trigger} className="bench-select-trigger" role="combobox"
      aria-label={label} aria-haspopup="listbox" aria-expanded={open} aria-controls={listId}
      aria-activedescendant={open && options[activeIndex] ? `${listId}-opt-${activeIndex}` : undefined}
      disabled={disabled} onClick={() => { if (open) close(); else show() }}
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
        } else if (event.key === 'Escape') {
          if (open) {
            event.preventDefault()
            close()
          }
        } else if (event.key === 'Tab') {
          close()
        }
      }}>
      <span>{selected?.label ?? ''}</span>
      <span className="bench-select-chevron" aria-hidden="true" />
    </button>
    {open && <div className={`bench-select-list${dropUp ? ' is-up' : ''}`} id={listId}
      role="listbox" aria-label={label} ref={list}
      style={{ maxHeight: listMaxHeight, left: shift }}>
      {options.map((option, index) => <div key={option.value || 'default'} role="option"
        id={`${listId}-opt-${index}`} data-index={index} aria-selected={option.value === value}
        aria-disabled={option.disabled || undefined}
        className={`bench-select-option${index === activeIndex ? ' is-active' : ''}`}
        onPointerDown={event => event.preventDefault()} onMouseEnter={() => setActive(index)}
        onClick={() => pick(option)}>{option.label}</div>)}
    </div>}
  </div>
}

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
  const [place, setPlace] = useState<{ left: number; top: number; maxHeight: number; minWidth: number } | null>(null)
  const listId = useId()
  const root = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const list = useRef<HTMLDivElement>(null)

  const query = filtering ? text.trim().toLocaleLowerCase() : ''
  const matched = useMemo(() => query
    ? options.filter(model => model.toLocaleLowerCase().includes(query))
    : [...options], [options, query])
  const visible = matched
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
    setPlace(null)
  }

  function pick(model: string) {
    onChange(model)
    close()
  }

  useEffect(() => {
    if (!open) return
    function outside(event: PointerEvent) {
      const target = event.target as Node | null
      if (target && (root.current?.contains(target) || list.current?.contains(target))) return
      close()
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  useEffect(() => {
    if (!open) return
    const container = list.current
    const option = container?.querySelector<HTMLElement>(`[data-index="${activeIndex}"]`)
    if (!container || !option) return
    const optionRect = option.getBoundingClientRect()
    const listRect = container.getBoundingClientRect()
    if (optionRect.top < listRect.top) container.scrollTop -= listRect.top - optionRect.top
    else if (optionRect.bottom > listRect.bottom) container.scrollTop += optionRect.bottom - listRect.bottom
  }, [open, activeIndex])

  useLayoutEffect(() => {
    if (!open) return
    function position() {
      const anchor = input.current?.getBoundingClientRect()
      const menu = list.current
      if (!anchor || !menu) return
      const margin = 8
      const gap = 4
      const viewportWidth = window.innerWidth
      const contentHeight = menu.scrollHeight + 2
      const below = Math.max(0, window.innerHeight - anchor.bottom - margin - gap)
      const above = Math.max(0, anchor.top - margin - gap)
      const up = below < Math.min(contentHeight, 220) && above > below
      const maxHeight = Math.max(96, Math.min(260, up ? above : below))
      const minWidth = Math.min(anchor.width, 420, viewportWidth - margin * 2)
      const width = Math.min(Math.max(menu.offsetWidth, minWidth), 420, viewportWidth - margin * 2)
      const left = Math.max(margin, Math.min(anchor.left, viewportWidth - width - margin))
      const top = up
        ? Math.max(margin, anchor.top - gap - Math.min(contentHeight, maxHeight))
        : anchor.bottom + gap
      setPlace({ left, top, maxHeight, minWidth })
    }
    position()
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    return () => {
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
    }
  }, [open, visible.length, query])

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
    {open && createPortal(<div className="bench-combobox-list library-reader-theme-dialog is-reader-theme-standard"
      id={listId} role="listbox" aria-label="模型" ref={list}
      style={place
        ? { left: place.left, top: place.top, maxHeight: place.maxHeight, minWidth: place.minWidth }
        : { left: 0, top: 0, maxHeight: 260, minWidth: 0, visibility: 'hidden' }}>
      {visible.map((model, index) => <div key={model} role="option" data-index={index}
        aria-selected={model === value} className={`bench-combobox-option${index === activeIndex ? ' is-active' : ''}`}
        onMouseDown={event => event.preventDefault()} onMouseEnter={() => setActive(index)}
        onClick={() => pick(model)}>{model}</div>)}
      {!visible.length && <div className="bench-combobox-more">没有匹配的模型</div>}
    </div>, document.body)}
  </div>
}

/** One submission form. A run is an immutable snapshot; there is no Agent directory. */
export function BenchRunEditor({ catalog, taskId, seed, version, onRun }: {
  catalog: BenchCatalog
  taskId: string
  seed?: BenchRun
  version?: BenchTaskVersion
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
  const dirtyCount = version?.dirtyFiles?.length ?? 0
  const versionProblem = !version
    ? '正在检查题目版本…'
    : version.error
      ? `题目版本不可用：${version.error}`
      : version.dirty
        ? `有未提交修改${dirtyCount ? `（${dirtyCount} 个文件）` : ''}，请先 git commit 保存为 ${version.nextVersionLabel}`
        : !version.versionLabel ? '题目还没有 Git 版本，请先提交。' : ''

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
    if (versionProblem) {
      setError(versionProblem)
      return
    }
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
      <button type="button" className="bench-action is-primary bench-run-submit"
        disabled={busy || !!versionProblem || !draft.harness || !draft.resource || !draft.model}
        onClick={() => void submit()}>{busy ? '提交中…' : '提交新 Agent 运行'}</button>
      <span className={`bench-run-version${versionProblem ? ' is-blocked' : ''}`}
        title={dirtyCount ? `未提交：${version?.dirtyFiles?.join('、')}` : undefined}>
        {versionProblem || <>题目版本 <code>{version?.versionLabel}</code></>}
      </span>
      <div className="bench-field bench-agent-harness">
        <span>Harness</span>
        <BenchSelect label="Harness" value={draft.harness} onChange={chooseHarness}
          options={catalog.harnesses.map(item => ({
            value: item.id,
            label: `${harnessLabel(item)}${item.installed ? '' : '（未安装）'}`,
            disabled: !item.installed,
          }))} />
      </div>
      <div className="bench-field bench-agent-supply">
        <span>供应</span>
        <BenchSelect label="供应" value={draft.resource} onChange={chooseResource}
          disabled={!harness?.resources.length}
          options={(harness?.resources ?? []).map(item => ({ value: item.id, label: item.label }))} />
      </div>
      <div className="bench-field bench-agent-model">
        <span>模型</span>
        <BenchModelPicker value={draft.model} options={resource?.models ?? []}
          disabled={!resource || !resource.models.length} onChange={chooseModel} />
      </div>
      {effortLevels.length > 0 && <div className="bench-field bench-agent-effort">
        <span>推理强度</span>
        <BenchSelect label="推理强度" value={draft.effort}
          onChange={effort => update({ effort })}
          options={[{ value: '', label: '默认（Harness）' },
            ...effortLevels.map(level => ({ value: level, label: level }))]} />
      </div>}
    </div>
    {error && <p className="bench-form-message is-error" role="alert">{error}</p>}
  </section>
}
