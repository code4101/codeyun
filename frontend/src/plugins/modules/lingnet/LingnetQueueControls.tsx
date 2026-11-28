import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { ChatModel, LingnetApi, OutboxItem, OutboxResult, SessionChannel } from '@lingnet/apiClient'
import { fitModelEffort, modelEfforts } from '@lingnet/chat/modelConfiguration'
import { friendlyResourceLabel } from '@lingnet/chat/resourceLabel'
import LingnetModelConfiguration, { type LingnetModelApi } from './LingnetModelConfiguration'
import './lingnetQueueControls.css'

type QueueControl = OutboxItem['control']
export type QueueModelApi = LingnetModelApi & Pick<LingnetApi, 'chatChannels' | 'chatBackends' | 'editOutboxControl'>
const inheritResource = '__inherit_queue_resource__'
const pad = (value: number) => String(value).padStart(2, '0')

function localValue(seconds: number) {
  const date = new Date((seconds || Math.ceil(Date.now() / 60000) * 60) * 1000)
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function pauseTime(seconds: number) {
  const date = new Date(seconds * 1000)
  return `${date.getMonth() + 1}月${date.getDate()}日 ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

const noop = () => {}

export function LingnetQueueControl({
  api, signal, item, blocked, draggable, lifted, readonly, dropSide, modelLabels, resourceLabels, update, edit, remove,
}: {
  api: LingnetModelApi; signal: AbortSignal
  item: OutboxItem; blocked: boolean; draggable: boolean; lifted: boolean; readonly: boolean; dropSide?: string
  modelLabels?: Record<string, string>; resourceLabels?: Record<string, string>
  update(control: QueueControl): void; edit(): void; remove(): void
}) {
  const [schedule, setSchedule] = useState<string>()
  useEffect(() => { if (readonly) setSchedule(undefined) }, [readonly])
  const pause = item.kind === 'pause'
  const resumeAt = Number(item.control.resume_at || 0)
  const resource = String(item.control.resource || '')
  const model = String(item.control.model || '')
  const modelLabel = modelLabels?.[model] || model || '账号默认模型'
  const supplyLabel = item.control.resource === undefined ? '沿用消息原供应'
    : resourceLabels?.[resource] || (resource ? friendlyResourceLabel(resource) : '组合供应')
  const summary = resumeAt ? `${pauseTime(resumeAt)} 后解除` : '暂停在此处'
  const tip = pause ? (readonly ? summary : resumeAt ? `${summary}；双击修改预约` : '手动暂停；双击预约继续时间')
    : `${supplyLabel} / ${modelLabel}${readonly ? '' : '；双击调整'}`
  const deleteLabel = pause ? '删除暂停器并立即继续' : '删除模型切换'
  const classes = ['queue-control', item.kind, blocked && 'blocked', draggable && 'movable', lifted && 'lifted',
    dropSide && `drop-${dropSide}`].filter(Boolean).join(' ')

  function begin() {
    if (readonly || schedule !== undefined || signal.aborted) return
    if (pause) setSchedule(localValue(resumeAt))
    else if (item.kind === 'model') edit()
  }

  function saveSchedule() {
    const seconds = new Date(schedule ?? '').getTime() / 1000
    if (readonly || !Number.isFinite(seconds) || seconds <= 0 || signal.aborted) return
    setSchedule(undefined)
    update({ resume_at: seconds })
  }

  return <div className={classes} draggable={!readonly && draggable && schedule === undefined} title={tip}
    onDoubleClick={event => { event.stopPropagation(); begin() }}>
    <span className="kind">{pause ? '暂停' : '模型'}</span>
    {pause ? !readonly && schedule !== undefined ? <div className="schedule-editor">
      <input value={schedule} type="datetime-local" aria-label="预约继续时间" onChange={event => setSchedule(event.currentTarget.value)}
        onKeyDown={event => {
          if (event.key !== 'Enter' && event.key !== 'Escape') return
          event.preventDefault()
          if (event.key === 'Enter') saveSchedule()
          else setSchedule(undefined)
        }} />
      <button type="button" className="primary" onClick={saveSchedule}>保存</button>
      <button type="button" onClick={() => setSchedule(undefined)}>取消</button>
    </div> : <span className="summary pause-summary">{summary}</span>
      : <span className="summary model-summary"><LingnetModelConfiguration mode="display" api={api} signal={signal}
        ai={item.ai} session={item.session_id} resource={resource} resourceLabel={supplyLabel} model={model}
        effort={String(item.control.effort || '')} labels={modelLabels ?? {}} channels={[]} efforts={[]} auto=""
        onPick={noop} onEffort={noop} onRefresh={noop} /></span>}
    {!readonly && <span className="tools" onDoubleClick={event => event.stopPropagation()}>
      {pause && schedule === undefined && <button type="button" onClick={event => { event.stopPropagation(); begin() }}>预约</button>}
      <button type="button" title={deleteLabel} aria-label={deleteLabel}
        onClick={event => { event.stopPropagation(); if (!signal.aborted) remove() }}>✕</button>
    </span>}
  </div>
}

interface Catalog {
  channels: SessionChannel[]
  models: ChatModel[]
  auto: Record<string, string>
}

export function LingnetQueueModelEditor({ item, api, signal, modelLabels, close, changed, errorMessage }: {
  item: OutboxItem; api: QueueModelApi; signal: AbortSignal; modelLabels?: Record<string, string>
  close(): void; changed(result: OutboxResult): void; errorMessage(reason: unknown): string
}) {
  const [resource, setResource] = useState(item.control.resource === undefined ? inheritResource : String(item.control.resource))
  const [model, setModel] = useState(String(item.control.model || ''))
  const [effort, setEffort] = useState(String(item.control.effort || ''))
  const [catalog, setCatalog] = useState<Catalog>({ channels: [], models: [], auto: {} })
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [saveError, setSaveError] = useState('')
  const [busy, setBusy] = useState(false)
  const saving = useRef(false)
  const current = useRef(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const { ai, session_id: session, id } = item

  useLayoutEffect(() => {
    current.current = true
    const element = dialog.current
    element?.showModal()
    return () => { current.current = false; element?.close() }
  }, [])

  const load = useCallback(async () => {
    if (signal.aborted) return
    setLoading(true)
    setLoadError('')
    try {
      const [supply, backends] = await Promise.all([api.chatChannels(ai), api.chatBackends()])
      if (!current.current || signal.aborted) return
      setCatalog({ channels: supply.channels, auto: supply.auto,
        models: supply.models ?? backends.find(info => info.id === ai)?.models ?? [] })
    } catch (reason) {
      if (current.current && !signal.aborted) setLoadError(errorMessage(reason))
    } finally {
      if (current.current && !signal.aborted) setLoading(false)
    }
  }, [ai, api, errorMessage, signal])
  useEffect(() => { void load() }, [load])

  const modelInfo = catalog.models.find(item => item.id === model)
  const fittedEffort = fitModelEffort(modelInfo, effort)
  const labels = { ...Object.fromEntries(catalog.models.map(item => [item.id, item.label])), ...modelLabels }
  const channels = item.control.resource !== undefined ? catalog.channels : [{
    resource: inheritResource, label: '沿用会话当前供应', account: true,
    families: [{ family: '', models: [...new Set(catalog.channels.flatMap(channel =>
      channel.families.flatMap(family => family.models)).concat(catalog.models.map(item => item.id)))] }],
  }, ...catalog.channels]

  function pick(resourceId: string, modelId: string) {
    setResource(resourceId)
    setModel(modelId)
    setEffort(fitModelEffort(catalog.models.find(item => item.id === modelId), fittedEffort))
  }

  async function finish(save: boolean) {
    if (saving.current || signal.aborted || (save && (loading || loadError))) return
    saving.current = true
    setBusy(true)
    setSaveError('')
    try {
      let control: QueueControl | undefined
      if (save) {
        control = { ...item.control, model, effort: fittedEffort }
        if (resource === inheritResource) delete control.resource
        else control.resource = resource
      }
      const result = await api.editOutboxControl(ai, session, id, control, false)
      if (result.item?.editing !== false) throw new Error(save ? '模型切换配置尚未被服务确认' : '编辑保护解除尚未被服务确认')
      if (!current.current || signal.aborted) return
      changed(result)
      close()
    } catch (reason) {
      if (current.current && !signal.aborted) setSaveError(errorMessage(reason))
    } finally {
      saving.current = false
      if (current.current && !signal.aborted) setBusy(false)
    }
  }

  return createPortal(<dialog className="lingnet-queue-model-dialog" ref={dialog} aria-labelledby={title}
    onCancel={event => { event.preventDefault(); void finish(false) }}>
    <header><h2 id={title}>调整模型切换</h2><button type="button" aria-label="关闭此对话框" disabled={busy}
      onClick={() => void finish(false)}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8m0-8-8 8" /></svg></button></header>
    {loadError && <div className="load-error" role="alert">{loadError} <button type="button" onClick={() => void load()}>重试</button></div>}
    <div className="queue-model-form">
      <LingnetModelConfiguration mode="draft" api={api} signal={signal} ai={ai} session={session} resource={resource} model={model}
        effort={fittedEffort} efforts={modelEfforts(modelInfo)} channels={channels} labels={labels} auto={catalog.auto[model] || ''}
        loading={loading} error={loadError} disabled={busy || (loading && !channels.length)}
        onPick={pick} onEffort={setEffort} onRefresh={() => void load()} />
    </div>
    {saveError && <p className="save-error" role="alert">{saveError}</p>}
    <footer>
      <button type="button" disabled={busy} onClick={() => void finish(false)}>取消</button>
      <button type="button" className="primary" disabled={busy || loading || !!loadError}
        onClick={() => void finish(true)}>{busy ? '处理中…' : '保存'}</button>
    </footer>
  </dialog>, document.body)
}
