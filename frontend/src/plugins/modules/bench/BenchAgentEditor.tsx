import React, { useMemo, useState } from 'react'
import type { BenchAgent, BenchAgentDraft, BenchCatalog, BenchCatalogHarness } from './benchApi'
import type { BenchRun } from './benchData'
import { formatDuration, runStatusLabel } from './BenchPanels'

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

export function BenchAgentEditor({ agent, catalog, taskId, taskTitle, runs, onOpenRun,
  onSave, onRun, onDelete }: {
  agent?: BenchAgent
  catalog: BenchCatalog
  taskId: string
  taskTitle: string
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
  const [modelFilter, setModelFilter] = useState('')
  const [busy, setBusy] = useState<'save' | 'run' | 'delete' | ''>('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const harness = catalog.harnesses.find(item => item.id === draft.harness)
  const resource = harness?.resources.find(item => item.id === draft.resource)
  const effort = harness?.efforts[draft.model]
  const effortLevels = effort?.levels ?? []
  const models = useMemo(() => {
    const query = modelFilter.trim().toLocaleLowerCase()
    if (!resource) return []
    if (!query) return resource.models
    return resource.models.filter(model => model.toLocaleLowerCase().includes(query) ||
      (query.length > 0 && model.includes(query)))
  }, [resource, modelFilter])
  // Some supplies expose hundreds of models; every option is still searchable,
  // but the native list stays short so it can be scanned.
  const MODEL_LIST_LIMIT = 60
  const visibleModels = useMemo(() => {
    if (models.length <= MODEL_LIST_LIMIT) return models
    return [...new Set([draft.model, ...models.slice(0, MODEL_LIST_LIMIT)])].filter(model => models.includes(model))
  }, [models, draft.model])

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
    setModelFilter('')
  }

  function chooseResource(id: string) {
    const next = harness?.resources.find(item => item.id === id)
    const nextModel = next && draft.model && next.models.includes(draft.model)
      ? draft.model
      : next?.models[0] ?? ''
    update({ resource: id, model: nextModel, effort: harness?.efforts[nextModel]?.default ?? '' })
    setModelFilter('')
  }

  function chooseModel(model: string) {
    update({ model, effort: harness?.efforts[model]?.default ?? '' })
  }

  async function save(): Promise<BenchAgent | undefined> {
    if (!draft.name.trim()) {
      setError('请填写 Agent 名称。')
      return undefined
    }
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
    if (!currentAgent || !window.confirm(`删除 Agent“${currentAgent.name}”？`)) return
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
      <header className="bench-doc-head">
        <div className="bench-kicker">{taskTitle}</div>
        <h1>{currentAgent?.name || '新建 Agent'}</h1>
      </header>
      <section className="bench-form-section">
        <label className="bench-field bench-field-wide">
          <span>名称</span>
          <input value={draft.name} placeholder="给这个 Agent 起个名字"
            onChange={event => update({ name: event.target.value })} />
        </label>
        <div className="bench-form-grid">
          <label className="bench-field">
            <span>Harness</span>
            <select value={draft.harness} onChange={event => chooseHarness(event.target.value)}>
              {catalog.harnesses.map(item => <option key={item.id} value={item.id}
                disabled={!item.installed}>{harnessLabel(item)}{item.installed ? '' : '（未安装）'}</option>)}
            </select>
          </label>
          <label className="bench-field">
            <span>供应</span>
            <select value={draft.resource} onChange={event => chooseResource(event.target.value)}
              disabled={!harness?.resources.length}>
              {(harness?.resources ?? []).map(item => <option key={item.id} value={item.id}>
                {item.label}
              </option>)}
            </select>
          </label>
        </div>
        <label className="bench-field bench-field-wide">
          <span>模型</span>
          {resource && resource.models.length > 20 && <input className="bench-model-filter" value={modelFilter}
            placeholder="筛选模型名称" onChange={event => setModelFilter(event.target.value)} />}
          <select value={draft.model} onChange={event => chooseModel(event.target.value)} disabled={!models.length}>
            {models.length === 0 && <option value="">没有匹配的模型</option>}
            {visibleModels.map(model => <option key={model} value={model}>{model}</option>)}
            {models.length > visibleModels.length &&
              <option value="" disabled>还有 {models.length - visibleModels.length} 个模型，输入名称筛选</option>}
          </select>
        </label>
        {effortLevels.length > 0 && <label className="bench-field bench-field-wide">
          <span>推理强度</span>
          <select value={draft.effort} onChange={event => update({ effort: event.target.value })}>
            <option value="">默认（由 Harness 决定）</option>
            {effortLevels.map(level => <option key={level} value={level}>{level}</option>)}
          </select>
        </label>}
      </section>
      <footer className="bench-form-actions">
        <button type="button" className="bench-action is-primary" disabled={busy !== ''} onClick={() => void save()}>
          {busy === 'save' ? '保存中…' : '保存'}
        </button>
        <button type="button" className="bench-action" disabled={busy !== '' || !currentAgent && !draft.name.trim()}
          onClick={() => void run()}>{busy === 'run' ? '启动中…' : '启动运行'}</button>
        {currentAgent && <button type="button" className="bench-action is-danger" disabled={busy !== ''}
          onClick={() => void remove()}>{busy === 'delete' ? '删除中…' : '删除'}</button>}
      </footer>
      {message && <p className="bench-form-message is-ok" role="status">{message}</p>}
      {error && <p className="bench-form-message is-error" role="alert">{error}</p>}
      {currentAgent && <section>
        <div className="bench-section-head"><h2>运行</h2></div>
        {runs.length ? <ul className="bench-agent-rows">
          {runs.map(run => <li key={run.id}>
            <button type="button" className="bench-agent-row" onClick={() => onOpenRun(run.id)}>
              <span className="bench-agent-row-name">{run.id}</span>
              <span className="bench-agent-row-meta">
                {formatDuration(run.durationMs)} · {runStatusLabel[run.status]}
              </span>
            </button>
          </li>)}
        </ul> : <p className="bench-muted">还没有运行记录。</p>}
      </section>}
    </article>
  </div>
}
