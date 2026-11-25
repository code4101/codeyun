import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  calculateStrategy,
  formatPackFullPurchaseSummary,
  formatPulls,
  getRechargeTotals,
  getRoundPresetName,
  loadRechargeState,
  nextRechargeRound,
  persistRechargeState,
  PRESETS,
  type Pack,
  type Round,
  type StrategyResult,
} from './rechargeCalculator'
import './recharge.css'

type NumberControl = 'sides' | 'right'

function NumberField({ id, label, value, step = 1, max, controls, onChange }: {
  id?: string
  label?: string
  value: number | null
  step?: number
  max?: number
  controls?: NumberControl
  onChange: (value: number | null) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const canDecrease = value === null || value > 0
  const canIncrease = max === undefined || value === null || value < max

  function clamp(next: number) {
    return Math.min(Math.max(0, next), max ?? Infinity)
  }

  function nudge(direction: 1 | -1) {
    if (direction === 1 ? !canIncrease : !canDecrease) return
    const current = Number(draft ?? value) || 0
    const currentDecimals = String(current).split('.')[1]?.length ?? 0
    const stepDecimals = String(step).split('.')[1]?.length ?? 0
    const next = Number((current + direction * step).toFixed(Math.max(currentDecimals, stepDecimals)))
    setDraft(null)
    onChange(clamp(next))
  }

  const decrement = <button type="button" aria-label={label ? `减少${label}` : '减少'}
    disabled={!canDecrease} onClick={() => nudge(-1)}>{controls === 'right' ? '▾' : '−'}</button>
  const increment = <button type="button" aria-label={label ? `增加${label}` : '增加'}
    disabled={!canIncrease} onClick={() => nudge(1)}>{controls === 'right' ? '▴' : '+'}</button>

  return <div className={`recharge-number recharge-number-${controls ?? 'plain'}`}>
    {controls === 'sides' && decrement}
    <input id={id} aria-label={label} type="number" min={0} max={max} step={step}
      value={draft ?? value ?? ''}
      onChange={event => {
        setDraft(event.currentTarget.value)
        const next = event.currentTarget.valueAsNumber
        onChange(Number.isFinite(next) ? clamp(next) : null)
      }}
      onBlur={() => setDraft(null)}
      onKeyDown={event => {
        if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
          event.preventDefault()
          nudge(event.key === 'ArrowUp' ? 1 : -1)
        }
      }} />
    {controls === 'sides' && increment}
    {controls === 'right' && <div className="recharge-number-arrows">{increment}{decrement}</div>}
  </div>
}

type Preset = typeof PRESETS[number]

function PresetMenu({ name, onPick }: { name: string; onPick: (preset: Preset) => void }) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)

  return <div ref={menu} className="recharge-presets"
    onMouseEnter={() => setOpen(true)}
    onMouseLeave={() => {
      if (!menu.current?.contains(document.activeElement) || document.activeElement === trigger.current) setOpen(false)
    }}
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false) }}
    onKeyDown={event => {
      if (event.key === 'Escape' && open) {
        event.stopPropagation()
        setOpen(false)
        trigger.current?.focus()
      }
    }}>
    <button ref={trigger} type="button" aria-expanded={open}
      onClick={event => setOpen(previous => event.detail === 0 ? !previous : true)}>
      {name} <span aria-hidden="true">▾</span>
    </button>
    {open && <div className="recharge-preset-menu" role="group" aria-label="礼包预设">
      {PRESETS.map(preset => <button key={preset.name} type="button" onClick={() => {
        trigger.current?.focus()
        setOpen(false)
        onPick(preset)
      }}>{preset.name}</button>)}
    </div>}
  </div>
}

function PackTable({ packs, onEdit, onRemove }: {
  packs: Pack[]
  onEdit: (index: number, field: keyof Pick<Pack, 'price' | 'pulls' | 'limit' | 'purchased'>, value: number | null) => void
  onRemove: (index: number) => void
}) {
  return <div className="recharge-table-scroll">
    <table aria-label="礼包配置">
      <thead><tr>
        <th scope="col">价格(元)</th><th scope="col">包含抽数</th><th scope="col">性价比</th>
        <th scope="col">限购(0=无限)</th><th scope="col">买满累计(抽/元)</th>
        <th scope="col">已购买</th><th scope="col">操作</th>
      </tr></thead>
      <tbody>
        {packs.length === 0 && <tr><td colSpan={7} className="recharge-empty">暂无数据</td></tr>}
        {packs.map((pack, index) => {
          const prefix = `礼包 ${index + 1}`
          const pulls = Number(pack.pulls)
          return <tr key={index}>
            <td><NumberField label={`${prefix} 价格`} value={pack.price} onChange={value => onEdit(index, 'price', value)} /></td>
            <td><NumberField label={`${prefix} 包含抽数`} value={pack.pulls} step={0.5} onChange={value => onEdit(index, 'pulls', value)} /></td>
            <td>{(pulls > 0 ? Number(pack.price) / pulls : 0).toFixed(2)}</td>
            <td><NumberField label={`${prefix} 限购`} value={pack.limit} onChange={value => onEdit(index, 'limit', value)} /></td>
            <td>{formatPackFullPurchaseSummary(packs, index)}</td>
            <td><NumberField label={`${prefix} 已购买`} value={pack.purchased} controls="right"
              max={pack.limit && pack.limit > 0 ? pack.limit : undefined} onChange={value => onEdit(index, 'purchased', value)} /></td>
            <td><button type="button" className="recharge-delete" aria-label={`删除${prefix}`} onClick={() => onRemove(index)}>删除</button></td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}

type Confirmation = { text: string; apply: () => void }

function ConfirmChange({ confirmation, onClose }: { confirmation: Confirmation; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])

  return <dialog ref={dialog} className="recharge-dialog" aria-labelledby="recharge-dialog-title"
    aria-describedby="recharge-dialog-description" onClose={onClose}
    onClick={event => { if (event.target === event.currentTarget) dialog.current?.close() }}>
    <div className="recharge-dialog-content">
      <header>
        <h3 id="recharge-dialog-title">提示</h3>
        <button type="button" className="recharge-close" aria-label="关闭" onClick={() => dialog.current?.close()}>×</button>
      </header>
      <p id="recharge-dialog-description">{confirmation.text}</p>
      <footer>
        <button type="button" onClick={() => dialog.current?.close()}>取消</button>
        <button type="button" className="recharge-primary" autoFocus onClick={() => {
          confirmation.apply()
          dialog.current?.close()
        }}>确定</button>
      </footer>
    </div>
  </dialog>
}

function Strategy({ result }: { result: StrategyResult }) {
  const section = useRef<HTMLElement>(null)
  useEffect(() => {
    if (result.message) return
    const timer = window.setTimeout(() => section.current?.scrollIntoView({ behavior: 'smooth' }), 100)
    return () => window.clearTimeout(timer)
  }, [result])

  return <section ref={section} id="result-section" className="recharge-card recharge-result" aria-labelledby="recharge-strategy">
    <h3 id="recharge-strategy">购买策略建议</h3>
    {result.message ? <p className="recharge-complete" role="status">{result.message}</p> : <div className="recharge-card-body">
      <dl className="recharge-metrics">
        <div><dt>预计总花费</dt><dd className="recharge-cost">{result.cost} <small>元</small></dd></div>
        <div><dt>获得额外抽数</dt><dd>{formatPulls(result.total_pulls)} <small>抽</small></dd></div>
        <div><dt>最终溢出</dt><dd className="recharge-surplus">{formatPulls(result.surplus)} <small>抽</small></dd></div>
      </dl>
      <h4>推荐购买顺序</h4>
      <ol className="recharge-strategy-list">
        {result.packs.map((item, index) => <li key={index} className={`recharge-strategy-${item.status}`}>
          <div className="recharge-strategy-name">
            <span className="recharge-round-tag">第 {item.round_idx} 轮</span>
            <strong>{item.name}</strong>
            <span>({item.price}元, {formatPulls(item.pulls)}抽)</span>
          </div>
          <div className="recharge-strategy-meta">
            <div>累计: {formatPulls(item.cumulative_pulls)}抽 / {item.cumulative_cost}元</div>
            <div>性价比: {item.unit_price.toFixed(2)} <span className="recharge-recommendation">{item.recommendation}</span></div>
          </div>
        </li>)}
      </ol>
    </div>}
  </section>
}

export default function RechargeRoute() {
  const [state, setState] = useState(loadRechargeState)
  const initialState = useRef(state)
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null)
  const [result, setResult] = useState<StrategyResult | null>(null)
  const [error, setError] = useState('')
  const { active_tab, rounds } = state
  const activeIndex = Number(active_tab)
  const round = rounds[activeIndex]
  const totals = getRechargeTotals(rounds)

  useEffect(() => {
    if (state === initialState.current) return
    try {
      persistRechargeState(state)
    } catch {
      setError('无法保存本地设置')
    }
  }, [state])

  function selectRound(index: number) {
    const tab = String(index)
    setState(previous => previous.active_tab === tab ? previous : { ...previous, active_tab: tab })
  }

  function updateRound(index: number, update: (round: Round) => Round) {
    setState(previous => ({ ...previous, rounds: previous.rounds.map((item, i) => i === index ? update(item) : item) }))
  }

  function addRound() {
    setState(previous => ({
      ...previous,
      rounds: [...previous.rounds, nextRechargeRound(previous.rounds)],
      active_tab: String(previous.rounds.length),
    }))
  }

  function confirmRemoveRound(index: number) {
    setConfirmation({
      text: '确定删除这一轮吗？',
      apply: () => setState(previous => {
        const next = previous.rounds.filter((_, i) => index !== i).map((item, i) => ({ ...item, id: i + 1 }))
        return { ...previous, rounds: next, active_tab: String(Math.max(0, next.length - 1)) }
      }),
    })
  }

  function confirmPreset(preset: Preset) {
    setConfirmation({
      text: `确定重置为"${preset.name}"吗？将丢失当前已填写的购买数量。`,
      apply: () => updateRound(activeIndex, item => ({ ...item, packs: preset.packs.map(pack => ({ ...pack })) })),
    })
  }

  function generateStrategy() {
    setError('')
    try {
      setResult(calculateStrategy(rounds))
    } catch (failure) {
      console.error(failure)
      setResult(null)
      setError('计算出错: ' + String(failure))
    }
  }

  return <div className="fanxiu-recharge">
    <header className="recharge-heading">
      <h2>凡修充值礼包优化计算器 (Beta)</h2>
      <p>基于背包算法的最优购买策略生成工具</p>
    </header>

    <section className="recharge-card" aria-labelledby="recharge-total">
      <h3 id="recharge-total">总计</h3>
      <div className="recharge-card-body recharge-totals">
        <dl><dt>总目标抽数</dt><dd>{formatPulls(totals.target)}</dd></dl>
        <p className="recharge-current" role="status">
          当前已拥有: <strong>{formatPulls(totals.pulls)}</strong> / {formatPulls(totals.target)} 抽
          {'　|　'}已花费: <strong>{totals.spent}</strong> 元
        </p>
      </div>
    </section>

    <section className="recharge-card recharge-rounds" aria-label="轮次配置">
      <div className="recharge-round-header">
        <div className="recharge-tabs" role="tablist" aria-label="轮次">
          {rounds.map((item, index) => <div className={index === activeIndex ? 'recharge-tab-active' : ''}
            key={item.id} role="presentation">
            <button type="button" id={`recharge-tab-${item.id}`} role="tab" aria-selected={index === activeIndex}
              aria-controls={`recharge-round-${item.id}`} tabIndex={index === activeIndex ? 0 : -1}
              onClick={() => selectRound(index)}
              onKeyDown={event => {
                const offsets: Record<string, number> = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: rounds.length - 1 }
                const requested = offsets[event.key]
                if (requested === undefined) return
                event.preventDefault()
                const next = (requested + rounds.length) % rounds.length
                selectRound(next)
                document.getElementById(`recharge-tab-${rounds[next].id}`)?.focus()
              }}>第 {item.id} 轮</button>
            <button type="button" className="recharge-close" aria-label={`删除第 ${item.id} 轮`}
              onClick={() => confirmRemoveRound(index)}>×</button>
          </div>)}
        </div>
        <button type="button" className="recharge-add-round" aria-label="添加轮次" onClick={addRound}>+</button>
      </div>
      {round && <div key={round.id} id={`recharge-round-${round.id}`} className="recharge-card-body"
        role="tabpanel" aria-labelledby={`recharge-tab-${round.id}`}>
        <div className="recharge-round-fields">
          <div><label htmlFor="recharge-target-pulls">本轮目标抽数</label>
            <NumberField id="recharge-target-pulls" label="本轮目标抽数" value={round.target_pulls} controls="sides"
              onChange={value => updateRound(activeIndex, item => ({ ...item, target_pulls: value }))} />
          </div>
          <div><label htmlFor="recharge-free-pulls">免费/灵石抽数</label>
            <NumberField id="recharge-free-pulls" label="免费/灵石抽数" value={round.free_pulls} controls="sides"
              onChange={value => updateRound(activeIndex, item => ({ ...item, free_pulls: value }))} />
          </div>
        </div>
        <div className="recharge-pack-header">
          <h4>礼包配置</h4>
          <div>
            <PresetMenu name={getRoundPresetName(round)} onPick={confirmPreset} />
            <button type="button" onClick={() => updateRound(activeIndex, item => ({
              ...item, packs: [...item.packs, { name: '新礼包', price: 0, pulls: 0, limit: 1, purchased: 0 }],
            }))}>+ 添加礼包</button>
          </div>
        </div>
        <PackTable packs={round.packs} onEdit={(index, field, value) => updateRound(activeIndex, item => ({
          ...item, packs: item.packs.map((pack, i) => i === index ? { ...pack, [field]: value } : pack),
        }))} onRemove={index => updateRound(activeIndex, item => ({
          ...item, packs: item.packs.filter((_, i) => i !== index),
        }))} />
      </div>}
    </section>

    <button type="button" className="recharge-primary recharge-calculate" onClick={generateStrategy}>生成最优购买序列</button>
    {error && <p role="alert" className="recharge-error">{error}</p>}
    {result && <Strategy result={result} />}
    {confirmation && <ConfirmChange confirmation={confirmation} onClose={() => setConfirmation(null)} />}
  </div>
}
