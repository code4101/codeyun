import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  FANXIU_CULTIVATION_REALMS,
  FANXIU_CULTIVATION_STAGES,
  analyzeCuijianStrategy,
  cultivationToValue,
  type FanxiuCultivationRealm,
  type FanxiuCultivationStage,
} from '@/features/fanxiu/fanxiuCuijian'
import {
  CUIJIAN_STORAGE_KEY,
  loadCuijianSettings,
  type CompanionSetting,
  type CuijianSettings,
} from './cuijianTrialSettings'
import './cuijianTrial.css'

const realmOptions = [...FANXIU_CULTIVATION_REALMS].reverse()
const gateFields = [
  ['hardScore', '第1关难度'],
  ['easyScore', '第2关难度'],
  ['tolerance', '容差'],
] as const

type NumberFieldProps = {
  value: number | null
  min: number
  max?: number
  label: string
  controls?: boolean
  onChange: (value: number | null) => void
}

function NumberField({ value, min, max, label, controls = true, onChange }: NumberFieldProps) {
  const [draft, setDraft] = useState<string | null>(null)
  const upperBound = max ?? Number.MAX_SAFE_INTEGER
  const canIncrease = value === null || value < upperBound
  const canDecrease = value === null || value > min

  function clamp(next: number) {
    return Math.min(upperBound, Math.max(min, next))
  }

  function step(direction: 1 | -1) {
    if (!(direction === 1 ? canIncrease : canDecrease)) return
    const current = Number(draft ?? value) || 0
    setDraft(null)
    onChange(clamp(current + direction))
  }

  return <div className={`cuijian-number${controls ? ' has-controls' : ''}`}>
    <input type="number" aria-label={label} min={min} max={max} step="any" value={draft ?? value ?? ''}
      onChange={event => {
        const input = event.currentTarget
        setDraft(input.value)
        onChange(Number.isNaN(input.valueAsNumber) ? null : clamp(input.valueAsNumber))
      }}
      onBlur={() => setDraft(null)}
      onKeyDown={event => {
        if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
          event.preventDefault()
          step(event.key === 'ArrowUp' ? 1 : -1)
        } else if (event.key === 'Enter') {
          setDraft(null)
        }
      }} />
    {controls && <div className="cuijian-step-buttons">
      <button type="button" tabIndex={-1} aria-label={`增加${label}`} disabled={!canIncrease}
        onMouseDown={event => event.preventDefault()} onClick={() => step(1)} />
      <button type="button" tabIndex={-1} aria-label={`减少${label}`} disabled={!canDecrease}
        onMouseDown={event => event.preventDefault()} onClick={() => step(-1)} />
    </div>}
  </div>
}

function TrialHelp() {
  const [open, setOpen] = useState(false)
  const anchor = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function handlePointerDown(event: PointerEvent) {
      if (event.target instanceof Node && !anchor.current?.contains(event.target)) setOpen(false)
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  return <div className="cuijian-help-anchor" ref={anchor}>
    <button type="button" className="cuijian-help-button" aria-label="查看淬剑试炼说明" aria-expanded={open}
      aria-controls={open ? 'cuijian-trial-help' : undefined} onClick={() => setOpen(!open)}>?</button>
    {open && <div className="cuijian-help-doc" id="cuijian-trial-help" role="region" aria-labelledby="cuijian-trial-help-title">
      <h4 id="cuijian-trial-help-title">淬剑试炼说明</h4>
      <p>等级数值以“大乘前期 1 层 = 201”为锚点，每升 1 层数值 +1。前期、中期、后期各 10 层，境界顺序按炼气到金仙连续递增。</p>
      <p>第 1 关和第 2 关各固定 5 人。默认前 5 人去第 1 关，后 5 人去第 2 关；默认能过时不调整，过不了才搜索新的 5+5 分配。</p>
      <p>容差表示可卡线范围：队伍总分达到“关卡难度 - 容差”就算可过。关卡配置第 2 行显示“当前分 + 还需升级数”。</p>
      <p>表格里的“再升几级”按当前推荐分队计算；需要补等级时优先给低等级仙侣，因为低等级升级经验更划算，而每级提供的数值都是 +1。</p>
    </div>}
  </div>
}

function companionValue(companion: CompanionSetting) {
  return cultivationToValue(companion.realm, companion.stage, companion.layer ?? 1)
}

export default function CuijianTrialRoute() {
  const [settings, setSettings] = useState(loadCuijianSettings)
  const savedSettings = useRef(settings)
  const companionValues = useMemo(() => settings.companions.map(companionValue), [settings.companions])
  const strategy = useMemo(() => analyzeCuijianStrategy(companionValues, {
    gate1: settings.hardScore ?? 0,
    gate2: settings.easyScore ?? 0,
    tolerance: settings.tolerance ?? 0,
  }), [companionValues, settings.hardScore, settings.easyScore, settings.tolerance])
  const { chosenSplit, upgradePlan, rows } = strategy

  useEffect(() => {
    if (settings === savedSettings.current) return
    try {
      window.localStorage.setItem(CUIJIAN_STORAGE_KEY, JSON.stringify(settings))
      savedSettings.current = settings
    } catch {
      // The calculator remains usable when browser storage is unavailable.
    }
  }, [settings])

  function updateCompanion(index: number, update: Partial<CompanionSetting>) {
    setSettings(previous => ({
      ...previous,
      companions: previous.companions.map((companion, slot) => slot === index ? { ...companion, ...update } : companion),
    }))
  }

  function refreshCompanions() {
    setSettings(previous => ({
      ...previous,
      companions: [...previous.companions].sort((left, right) => companionValue(right) - companionValue(left)),
    }))
  }

  function updateGate(field: typeof gateFields[number][0], value: CuijianSettings[typeof field]) {
    setSettings(previous => ({ ...previous, [field]: value }))
  }

  return <div className="cuijian-page">
    <div className="cuijian-shell">
      <section className="cuijian-card" aria-labelledby="cuijian-stage-title">
        <header className="cuijian-card-header">
          <h2 id="cuijian-stage-title">关卡配置</h2>
          <TrialHelp />
        </header>
        <div className="cuijian-card-body">
          <div className="cuijian-stage-grid">
            {gateFields.map(([field, label]) => <div className="cuijian-field" key={field}>
              <span className="cuijian-field-label">{label}</span>
              <NumberField label={label} value={settings[field]} onChange={value => updateGate(field, value)}
                min={0} controls={field !== 'tolerance'} />
            </div>)}
          </div>
          <div className="cuijian-strategy-grid">
            <output className="cuijian-score" aria-label="第1关当前分与还需升级数">
              <strong>{chosenSplit.gate1Team.sum}</strong><span>+{upgradePlan.gate1Delta}</span>
            </output>
            <output className="cuijian-score" aria-label="第2关当前分与还需升级数">
              <strong>{chosenSplit.gate2Team.sum}</strong><span>+{upgradePlan.gate2Delta}</span>
            </output>
          </div>
        </div>
      </section>
      <section className="cuijian-card" aria-labelledby="cuijian-companion-title">
        <header className="cuijian-card-header">
          <h2 id="cuijian-companion-title">仙侣等级</h2>
          <button type="button" className="cuijian-refresh-button" onClick={refreshCompanions}>更新</button>
        </header>
        <div className="cuijian-card-body cuijian-table-wrap">
          <table className="cuijian-table" aria-labelledby="cuijian-companion-title">
            <thead>
              <tr>
                <th className="cuijian-index" scope="col">#</th>
                <th className="cuijian-realm" scope="col">境界</th>
                <th className="cuijian-stage" scope="col">小境界</th>
                <th className="cuijian-layer" scope="col">层数</th>
                <th className="cuijian-result" scope="col">数值</th>
                <th className="cuijian-result" scope="col">去第几关</th>
                <th className="cuijian-result" scope="col">再升几级</th>
              </tr>
            </thead>
            <tbody>
              {settings.companions.map((companion, index) => {
                const row = rows[index]
                const slot = index + 1
                return <tr key={index}>
                  <td className="cuijian-index"><span className="cuijian-index-badge">{slot}</span></td>
                  <td><select className="cuijian-select" aria-label={`仙侣 ${slot} 境界`} value={companion.realm}
                    onChange={event => updateCompanion(index, { realm: event.target.value as FanxiuCultivationRealm })}>
                    {realmOptions.map(realm => <option key={realm}>{realm}</option>)}
                  </select></td>
                  <td><select className="cuijian-select" aria-label={`仙侣 ${slot} 小境界`} value={companion.stage}
                    onChange={event => updateCompanion(index, { stage: event.target.value as FanxiuCultivationStage })}>
                    {FANXIU_CULTIVATION_STAGES.map(stage => <option key={stage}>{stage}</option>)}
                  </select></td>
                  <td className="cuijian-layer-field">
                    <NumberField label={`仙侣 ${slot} 层数`} value={companion.layer} min={1} max={10}
                      onChange={layer => updateCompanion(index, { layer })} />
                  </td>
                  <td className="cuijian-result"><span className="cuijian-value-badge">{companionValues[index]}</span></td>
                  <td className="cuijian-result"><span className={`cuijian-tag ${row.gateKey}`}>{row.gateLabel}</span></td>
                  <td className="cuijian-result">
                    <span className={`cuijian-delta${row.delta === 0 ? ' is-idle' : ''}`}>
                      {row.delta > 0 ? `+${row.delta}` : '0'}
                    </span>
                  </td>
                </tr>
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  </div>
}
