import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import type { ChannelAvailability, CombinationState, LingnetApi, SessionChannel } from '@lingnet/apiClient'
import { canonicalModel } from '@lingnet/modelAliases'
import { friendlyResourceLabel } from '@lingnet/chat/resourceLabel'
import { effortLabel } from '@lingnet/chat/modelConfiguration'
import { updateOverflowTitle } from '@lingnet/overflowTitle'
import { LingnetToolbarSelect } from './LingnetToolbarSelect'
import { LingnetQuotaDetails, LingnetSupplierQuota } from './LingnetQuotaDetails'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'
import './lingnetModelConfiguration.css'

type ModelPickSource = 'supplier' | 'model'
export type LingnetModelApi = Pick<LingnetApi, 'combinationState' | 'activateCombination' | 'resourceQuota'>

function Availability({ availability }: { availability?: ChannelAvailability }) {
  return availability && <span className={`availability${availability.phase === 'peak' ? ' peak' : ''}`}
    title={availability.phase_title}>{availability.phase_label}</span>
}

export default function LingnetModelConfiguration({
  api, signal, ai, session, resource, model, effort, channels, labels, efforts, auto,
  mode, resourceLabel, revision, loading, error, disabled, onPick, onEffort, onRefresh,
}: {
  api: LingnetModelApi; signal: AbortSignal
  ai: string; session: string; resource: string; model: string; effort: string
  channels: SessionChannel[]; labels: Record<string, string>; efforts: string[]; auto: string
  mode: 'live' | 'draft' | 'display'; resourceLabel?: string; revision?: number; loading?: boolean; error?: string; disabled?: boolean
  onPick(resource: string, model: string, source: ModelPickSource): void
  onEffort(value: string): void
  onRefresh(): void
}) {
  const id = useId()
  const supplierAnchor = useRef<HTMLButtonElement>(null)
  const modelAnchor = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const modelList = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState<'supplier' | 'model'>()
  const [query, setQuery] = useState('')
  const [quota, setQuota] = useState<{ resource: string; label: string }>()
  const [loaded, setLoaded] = useState<{ scope: string; value: CombinationState }>()
  const [switchError, setSwitchError] = useState('')
  const [combinationError, setCombinationError] = useState('')
  const [switching, setSwitching] = useState(false)
  const activating = useRef(false)
  const combinationVersion = useRef(0)
  const scope = JSON.stringify([ai, session, model, resource])
  const currentScope = useRef<string | undefined>(scope)
  const supplier = open === 'supplier'
  const combination = loaded?.scope === scope ? loaded.value : undefined
  const labelOf = (value: string) => value ? labels[canonicalModel(value)] ?? canonicalModel(value) : '默认'
  const current = channels.find(channel => channel.resource === resource)
  const shown = resource ? current : channels.find(channel => channel.combination) || channels.find(channel => channel.resource === auto)
  const groups = [...channels].sort((a, b) => Number(!!b.combination) - Number(!!a.combination)).map(channel => {
    const families = channel.families.map(family => ({
      family: channel.combination || channel.families.length > 1 ? family.family : '', models: family.models,
    })).filter(family => family.models.length > 0)
    if (channel.account) families.unshift({ family: '', models: [''] })
    return { ...channel, families }
  }).filter(group => group.families.length > 0)
  const browsing = groups.find(group => group.resource === (shown?.resource ?? resource))
  const filter = query.trim().toLowerCase()
  const supplyGroups = groups.filter(group => group.label.toLowerCase().includes(filter))
  const modelFamilies = browsing?.families.map(family => ({ ...family, models: family.models.filter(value =>
    [value, labelOf(value)].some(text => text.toLowerCase().includes(filter))) })).filter(family => family.models.length > 0) ?? []
  const providerLabel = resource ? current?.label || resourceLabel || friendlyResourceLabel(resource)
    : resourceLabel || (combination?.candidates.length === 1 ? combination.candidates[0]!.label : shown?.label || (error ? '供应暂不可用' : '组合供应'))
  const activeCandidate = combination?.candidates.find(item => item.resource === combination.active || item.active)
  const quotaCandidate = activeCandidate || combination?.candidates.find(item => item.compatible && item.state !== 'exhausted')
  const activeAnchor = supplier ? supplierAnchor : modelAnchor
  useConversationPopover(!!open, activeAnchor, panel, 'top-end', arrow)

  useLayoutEffect(() => {
    currentScope.current = scope
    return () => { currentScope.current = undefined }
  }, [scope])
  useEffect(() => { if (disabled) setOpen(undefined) }, [disabled])
  useEffect(() => {
    if (mode !== 'live' || !supplier || resource || signal.aborted) return
    let current = true
    function refresh() {
      if (activating.current) return
      const latest = ++combinationVersion.current
      void api.combinationState(ai, model, session).then(value => {
        if (current && latest === combinationVersion.current && !signal.aborted) {
          setLoaded({ scope, value })
          setCombinationError('')
        }
      }, reason => {
        if (current && latest === combinationVersion.current && !signal.aborted) setCombinationError(errorMessage(reason))
      })
    }
    refresh()
    const timer = window.setInterval(() => { if (!document.hidden) refresh() }, 30_000)
    return () => { current = false; window.clearInterval(timer) }
  }, [api, ai, mode, model, resource, revision, scope, session, signal, supplier])

  useEffect(() => {
    if (!open) return
    const anchor = activeAnchor.current
    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !panel.current?.contains(event.target) && !anchor?.contains(event.target)) setOpen(undefined)
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape' || !(event.target instanceof Node)
        || (!panel.current?.contains(event.target) && !anchor?.contains(event.target))) return
      event.preventDefault()
      event.stopPropagation()
      setOpen(undefined)
      anchor?.focus()
    }
    const visibility = new IntersectionObserver(entries => {
      if (entries.some(entry => !entry.isIntersecting)) setOpen(undefined)
    })
    if (anchor) visibility.observe(anchor)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape, true)
    return () => {
      visibility.disconnect()
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape, true)
    }
  }, [activeAnchor, open])

  useEffect(() => {
    if (open === 'model') modelList.current?.querySelector('.picked')?.scrollIntoView({ block: 'nearest' })
  }, [open])
  useEffect(() => {
    if (open === 'model') modelList.current?.querySelectorAll('details').forEach(branch => { branch.open = true })
  }, [open, query])

  function toggle(next: 'supplier' | 'model') {
    if (disabled || signal.aborted) return
    if (open === next) { setOpen(undefined); return }
    setOpen(next)
    setQuery('')
    setQuota(undefined)
    setSwitchError('')
    setCombinationError('')
    onRefresh()
  }

  async function activate(next: string) {
    if (mode !== 'live' || disabled || signal.aborted || activating.current) return
    setSwitchError('')
    activating.current = true
    ++combinationVersion.current
    setSwitching(true)
    try {
      const value = await api.activateCombination(ai, model, session, next)
      if (!signal.aborted && currentScope.current === scope) {
        setLoaded({ scope, value })
        setOpen(undefined)
      }
    } catch (reason) {
      if (!signal.aborted && currentScope.current === scope) setSwitchError(errorMessage(reason))
    } finally {
      activating.current = false
      if (!signal.aborted && currentScope.current !== undefined) setSwitching(false)
    }
  }

  function chooseSupply(next: typeof groups[number]) {
    const models = next.families.flatMap(family => family.models)
    const compatible = models.find(value => value === model)
      ?? models.find(value => canonicalModel(value) === canonicalModel(model))
    onPick(next.resource, compatible ?? models[0] ?? '', 'supplier')
    setOpen(undefined)
  }

  function renderModel(value: string) {
    const picked = shown?.resource === browsing?.resource && model === value
    return <button key={value} type="button" className={`item${picked ? ' picked' : ''}`}
      aria-pressed={picked} title={value ? undefined : '使用账号默认模型'}
      onClick={() => {
        if (browsing) onPick(browsing.resource, value, 'model')
        setOpen(undefined)
      }}>
      <span className="check" aria-hidden="true">{picked ? '✓' : ''}</span><OverflowLabel>{labelOf(value)}</OverflowLabel>
    </button>
  }

  return <span className="model-configuration lingnet-model-config">
    <span className="channel">
      {mode === 'display' ? <OverflowLabel className="display-part provider">{providerLabel}</OverflowLabel>
        : <button ref={supplierAnchor} type="button" className="channel-part provider-button" disabled={disabled}
          aria-expanded={supplier} aria-controls={supplier ? id : undefined} aria-label={`选择供应：${providerLabel}`}
          onClick={() => toggle('supplier')}>
          <OverflowLabel className="provider">{providerLabel}</OverflowLabel>
          <Availability availability={resource ? current?.availability : undefined} />
        </button>}
      <span className="sep">/</span>
      {mode === 'display' ? <OverflowLabel className="display-part model-name">{labelOf(model)}</OverflowLabel>
        : <button ref={modelAnchor} type="button" className="channel-part model-button" disabled={disabled}
          aria-expanded={open === 'model'} aria-controls={open === 'model' ? id : undefined} aria-label={`选择模型：${labelOf(model)}`}
          onClick={() => toggle('model')}>
          <OverflowLabel className="model-name">{labelOf(model)}</OverflowLabel>
        </button>}
    </span>
    {mode === 'display' ? effort && <span className="effort-value">{effortLabel(effort)}</span>
      : efforts.length > 0 && <LingnetToolbarSelect className="effort" ariaLabel="思考强度" value={effort}
        options={efforts.map(value => [value, effortLabel(value)] as const)} arrow disabled={disabled} onChange={onEffort} />}
    {open && createPortal(<div id={id} ref={panel} className="lingnet-composer-popover lingnet-model-picker"
      role="dialog" aria-label={supplier ? '选择供应' : '选择模型'}>
      {supplier ? quota ? <div className="quota-pane">
        <button className="quota-back" type="button" title="返回供应列表" onClick={() => setQuota(undefined)}>‹ 返回</button>
        <LingnetQuotaDetails api={api} signal={signal} {...quota} />
      </div> : <>
        {groups.length > 6 && <input className="search" placeholder="搜索供应" aria-label="搜索供应" value={query}
          onChange={event => setQuery(event.currentTarget.value)} />}
        <div className="suppliers" aria-label="供应">
          {supplyGroups.map(group => {
            const picked = shown?.resource === group.resource
            return <div className="supplier-row" key={group.resource}>
              <button type="button" className={`supplier${picked ? ' picked' : ''}`} aria-pressed={picked}
                onClick={() => chooseSupply(group)}>
                <span className="check" aria-hidden="true">{picked ? '✓' : ''}</span>
                <span className="supplier-label">{group.label}</span><Availability availability={group.availability} />
              </button>
              {group.resource && <LingnetSupplierQuota api={api} signal={signal} resource={group.resource} label={group.label}
                onOpen={() => setQuota({ resource: group.resource, label: group.label })} />}
            </div>
          })}
          {!supplyGroups.length && <p className="empty">{loading ? '正在加载供应…' : error ? '供应加载失败，重新打开重试' : '没有匹配的供应'}</p>}
        </div>
        {!resource && !!combination?.candidates.length && <div className="combination-list">
          <div className="group">组合供应 · {labelOf(combination.model || model)}</div>
          {combination.candidates.map((item, index) => {
            const active = item.resource === activeCandidate?.resource
            return <div className="supply-row" key={item.resource}>
              <button type="button" className={`supply${active ? ' active' : ''}`} aria-current={active || undefined}
                disabled={switching || item.state === 'exhausted' || !item.compatible} title={item.reason || undefined}
                onClick={() => void activate(item.resource)}>
                <span>{index + 1}. {item.label}</span><Availability availability={item.availability} />
                {active ? <span className="active-label">当前</span>
                  : !activeCandidate && item.resource === quotaCandidate?.resource && <span className="default-label">默认</span>}
                {item.pending && <span>（下一轮）</span>}{item.state === 'exhausted' && <span> · 额度不足</span>}
                {!item.compatible && <span> · 不兼容</span>}
              </button>
              <LingnetSupplierQuota api={api} signal={signal} resource={item.resource} label={item.label}
                onOpen={() => setQuota({ resource: item.resource, label: item.label })} />
            </div>
          })}
        </div>}
        {(switchError || combinationError) && <p className="empty switch-error" role="alert">{switchError || combinationError}</p>}
      </> : <>
        <div className="pane-label">{browsing?.label || providerLabel} · 模型</div>
        {(browsing?.families.reduce((count, family) => count + family.models.length, 0) ?? 0) > 12
          && <input className="search" placeholder="搜索模型" aria-label="搜索模型" value={query}
            onChange={event => setQuery(event.currentTarget.value)} />}
        <div className="list" ref={modelList} aria-label="模型">
          {modelFamilies.map((family, index) => family.family ? <details className="model-family" key={family.family} open>
            <summary><svg className="tree-caret" viewBox="0 0 16 16" aria-hidden="true"><path d="m6 4 4 4-4 4" /></svg>{family.family}</summary>
            <div className="model-children">{family.models.map(renderModel)}</div>
          </details> : <React.Fragment key={index}>{family.models.map(renderModel)}</React.Fragment>)}
          {!modelFamilies.length && <p className="empty">{loading ? '正在加载模型…' : '没有匹配的模型'}</p>}
        </div>
      </>}
      <span ref={arrow} className="lingnet-composer-arrow" aria-hidden="true" />
    </div>, conversationPopoverTarget(activeAnchor.current))}
  </span>
}

function OverflowLabel({ children, className }: { children: string; className?: string }) {
  const label = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const element = label.current
    if (!element) return
    element.removeAttribute('title')
    element.addEventListener('mouseenter', updateOverflowTitle)
    return () => element.removeEventListener('mouseenter', updateOverflowTitle)
  }, [children])
  return <span ref={label} className={className}>{children}</span>
}
