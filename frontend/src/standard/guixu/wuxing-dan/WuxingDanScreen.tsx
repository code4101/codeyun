import katex from 'katex'
import 'katex/dist/katex.min.css'
import React, { useEffect, useMemo, useRef, useState } from 'react'
import { formatChineseCompactNumber } from '../../../utils/numberFormat'
import styles from './wuxing-dan.module.css'
import {
  HERBAL_BATH_DAYS,
  HERBAL_BATH_HERB_COUNT,
  HERBAL_BATH_HERB_TIERS,
  HERBAL_BATH_ROWS,
} from './herbalBath'
import { BODY_PILL_ROWS } from './bodyPill'
import {
  bestScenarioRanges,
  CRAFT_DAYS_REDUCTION_STEP,
  createScenario,
  defaultConfig,
  formatNumber,
  loadConfig,
  MAX_BASE_WUXING,
  MAX_CRAFT_DAYS_REDUCTION_PCT,
  MIN_BASE_WUXING,
  PILL_QUALITY_OPTIONS,
  PILL_TIER_OPTIONS,
  rankScenarios,
  saveConfig,
  scenarioParameters,
  type WuxingDanConfig,
  type WuxingDanPillTier,
  type WuxingDanQuality,
  type WuxingDanSource,
} from './wuxingDan'

const scenarioColors: Record<string, string> = {
  'buy-2-mid': '#d99a2b',
  'buy-3-mid': '#2aa889',
  'craft-3-top': '#4f7cff',
  'craft-4-mid': '#8a63d2',
  'craft-4-upper': '#c25b6b',
  'craft-4-top': '#1f8f7a',
}

const fallbackColors = ['#b07d3c', '#5a8f5a', '#8f6fb3', '#3f8fb0', '#c46a4a', '#7a8a3a']

const SLIDER_MIN = MIN_BASE_WUXING
const SLIDER_MAX = MAX_BASE_WUXING
const SLIDER_STEPS = SLIDER_MAX - SLIDER_MIN

function sliderPosition(value: number): number {
  if (!Number.isFinite(value) || value <= SLIDER_MIN) return 0
  if (value >= SLIDER_MAX) return SLIDER_STEPS
  return Math.round(value - SLIDER_MIN)
}

function sliderValue(position: number): number {
  return Math.round(SLIDER_MIN + Math.min(SLIDER_STEPS, Math.max(0, position)))
}

function numberFromInput(raw: string): number {
  if (raw.trim() === '') return 0
  const value = Number(raw)
  return Number.isFinite(value) ? value : 0
}

function StepperButton(props: {
  direction: 'left' | 'right'
  label: string
  disabled: boolean
  onClick: () => void
}) {
  return <button
    type="button"
    className={styles.stepButton}
    aria-label={props.label}
    disabled={props.disabled}
    onMouseDown={event => event.preventDefault()}
    onClick={props.onClick}
  >
    <svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">
      <path
        d={props.direction === 'left' ? 'M10 3.5 5.5 8l4.5 4.5' : 'M6 3.5 10.5 8 6 12.5'}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  </button>
}

function NumberField(props: {
  value: number
  label: string
  onChange: (value: number) => void
  suffix?: string
  min?: number
  max?: number
  step?: number
  snapToStep?: boolean
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const cancelEdit = useRef(false)
  const min = props.min ?? 0
  const step = props.step ?? 1
  const max = props.max

  function normalize(raw: string): number {
    const parsed = numberFromInput(raw)
    const clamped = Math.min(max ?? Infinity, Math.max(min, parsed))
    if (!props.snapToStep) return clamped
    return Math.min(max ?? Infinity, Math.max(min, Math.round(clamped / step) * step))
  }

  const draftValue = normalize(draft)
  const atMin = draftValue <= min
  const atMax = max !== undefined && draftValue >= max

  function startEditing() {
    cancelEdit.current = false
    setDraft(String(props.value))
    setEditing(true)
  }

  function finishEditing() {
    if (cancelEdit.current) {
      cancelEdit.current = false
      setEditing(false)
      return
    }
    props.onChange(normalize(draft))
    setEditing(false)
  }

  function adjust(direction: -1 | 1) {
    const next = normalize(String(draftValue + direction * step))
    setDraft(String(next))
  }

  if (!editing) {
    const text = `${formatNumber(props.value)}${props.suffix ?? ''}`
    return <button
      type="button"
      className={styles.valueDisplay}
      aria-label={`${props.label}：${text}，双击编辑`}
      onDoubleClick={startEditing}
      onKeyDown={event => {
        if (event.key === 'Enter' || event.key === 'F2' || event.key === ' ') {
          event.preventDefault()
          startEditing()
        }
      }}
    >
      <span>{formatNumber(props.value)}</span>
      {props.suffix && <span className={styles.suffix}>{props.suffix}</span>}
    </button>
  }

  return <span className={styles.field}>
    <StepperButton direction="left" label={`减少${props.label}`} disabled={atMin} onClick={() => adjust(-1)} />
    <input
      type="number"
      inputMode="decimal"
      min={min}
      max={max}
      step={step}
      value={draft}
      autoFocus
      aria-label={props.label}
      onFocus={event => event.currentTarget.select()}
      onChange={event => setDraft(event.target.value)}
      onBlur={finishEditing}
      onKeyDown={event => {
        if (event.key === 'Enter') {
          event.preventDefault()
          event.currentTarget.blur()
        } else if (event.key === 'Escape') {
          event.preventDefault()
          cancelEdit.current = true
          event.currentTarget.blur()
        }
      }}
    />
    <StepperButton direction="right" label={`增加${props.label}`} disabled={atMax} onClick={() => adjust(1)} />
    {props.suffix && <span className={styles.suffix}>{props.suffix}</span>}
  </span>
}

function scenarioColor(id: string): string {
  const known = scenarioColors[id]
  if (known) return known
  let hash = 0
  for (let index = 0; index < id.length; index += 1) {
    hash = (hash * 31 + id.charCodeAt(index)) >>> 0
  }
  return fallbackColors[hash % fallbackColors.length]
}

function percent(value: number | null): string {
  return value === null ? '—' : `${Math.round(value)}%`
}

export default function WuxingDanScreen() {
  const [config, setConfig] = useState<WuxingDanConfig>(loadConfig)
  const [draftSource, setDraftSource] = useState<WuxingDanSource>('craft')
  const [draftTier, setDraftTier] = useState<WuxingDanPillTier>(3)
  const [draftQuality, setDraftQuality] = useState<WuxingDanQuality>(2)

  useEffect(() => { saveConfig(config) }, [config])

  const ranked = useMemo(
    () => rankScenarios(config.baseWuxing, config.craftDaysReductionPct, config.scenarios),
    [config.baseWuxing, config.craftDaysReductionPct, config.scenarios],
  )
  const fastest = ranked[0] ?? null
  const fastestColor = fastest ? scenarioColor(fastest.scenario.id) : undefined

  const bestRanges = useMemo(
    () => bestScenarioRanges(config.scenarios, config.craftDaysReductionPct),
    [config.scenarios, config.craftDaysReductionPct],
  )
  const segments = useMemo(() => bestRanges.map(range => {
    const from = sliderPosition(Math.max(SLIDER_MIN, range.from))
    const to = range.to === null ? SLIDER_STEPS : sliderPosition(range.to)
    return {
      scenario: config.scenarios[range.scenarioIndex],
      left: Math.min(from, to) / SLIDER_STEPS * 100,
      width: Math.max(0, Math.abs(to - from)) / SLIDER_STEPS * 100,
    }
  }), [bestRanges, config.scenarios])

  function addScenario() {
    setConfig(previous => ({
      ...previous,
      scenarios: [
        ...previous.scenarios,
        createScenario(draftSource, draftTier, draftQuality, previous.scenarios),
      ],
    }))
  }

  function removeScenario(id: string) {
    setConfig(previous => ({
      ...previous,
      scenarios: previous.scenarios.filter(scenario => scenario.id !== id),
    }))
  }

  function renameScenario(id: string, label: string) {
    setConfig(previous => ({
      ...previous,
      scenarios: previous.scenarios.map(scenario => scenario.id === id
        ? { ...scenario, label }
        : scenario),
    }))
  }

  const craftFormula = useMemo(() => katex.renderToString(
    String.raw`t_r = \begin{cases} t, & t \le 1 \\ \max\left(1,\operatorname{round}\left(t\left(1-\frac{r}{100}\right)\right)\right), & t > 1 \end{cases}`,
    { displayMode: true, throwOnError: false },
  ), [])

  const formula = useMemo(() => katex.renderToString(
    String.raw`v_2 = \frac{n\,m\,(v_0 + v_1)}{t_r + n\,m} \qquad D = 1000\,\frac{v_0}{v_2}`,
    { displayMode: true, throwOnError: false },
  ), [])

  return <main className={styles.page}>
    <header className={styles.head}>
      <h1>悟性丹效益</h1>
      <button type="button" className={styles.reset} onClick={() => setConfig(defaultConfig())}>恢复默认</button>
    </header>

    <section className={styles.controls} aria-label="基础参数">
      <div className={styles.v0Row}>
        <span className={styles.paramPair}>
          <span className={styles.v0Label}>已有悟性 v<sub>0</sub></span>
          <span className={styles.equals}>=</span>
          <NumberField
            value={config.baseWuxing}
            label="已有悟性"
            suffix="%"
            min={MIN_BASE_WUXING}
            max={MAX_BASE_WUXING}
            onChange={value => setConfig(previous => ({ ...previous, baseWuxing: value }))}
          />
        </span>
        <span className={styles.paramPair}>
          <span className={styles.v0Label}>减工期 r</span>
          <span className={styles.equals}>=</span>
          <NumberField
            value={config.craftDaysReductionPct}
            label="减工期百分比"
            suffix="%"
            step={CRAFT_DAYS_REDUCTION_STEP}
            min={0}
            max={MAX_CRAFT_DAYS_REDUCTION_PCT}
            snapToStep
            onChange={value => setConfig(previous => ({ ...previous, craftDaysReductionPct: value }))}
          />
        </span>
      </div>
      <div className={styles.sliderRow}>
        <span className={styles.sliderEnd}>{MIN_BASE_WUXING}</span>
        <div className={styles.sliderTrackWrap}>
          <div className={styles.sliderTrack} aria-hidden="true">
            {segments.map((segment, index) => <span
              key={`segment-${index}`}
              className={styles.segment}
              style={{ left: `${segment.left}%`, width: `${segment.width}%`, background: scenarioColor(segment.scenario.id) }}
            />)}
          </div>
          <input
            type="range"
            className={styles.slider}
            min={0}
            max={SLIDER_STEPS}
            step={1}
            value={sliderPosition(config.baseWuxing)}
            aria-label="拖动调整已有悟性"
            style={{ '--active': fastestColor } as React.CSSProperties}
            onChange={event => setConfig(previous => ({ ...previous, baseWuxing: sliderValue(Number(event.target.value)) }))}
          />
        </div>
        <span className={styles.sliderEnd}>{MAX_BASE_WUXING}</span>
      </div>
    </section>

    <div className={styles.tableWrap}>
      <table className={styles.table} aria-label="悟性丹时间效益对比表">
        <thead>
          <tr>
            <th scope="col">方案</th>
            <th scope="col">炼制 t <span>天</span></th>
            <th scope="col">产量 n <span>颗/炉</span></th>
            <th scope="col">持续 m <span>天/颗</span></th>
            <th scope="col">额外增速 v<sub>1</sub></th>
            <th scope="col">折算速度 v<sub>2</sub></th>
            <th scope="col">节省时间</th>
            <th scope="col">原 1000 天现需</th>
            <th scope="col" aria-label="操作" />
          </tr>
        </thead>
        <tbody>
          {ranked.length === 0 && <tr>
            <td colSpan={9} className={styles.empty}>还没有方案，在下方选择来源、品阶、品质后添加。</td>
          </tr>}
          {ranked.map(({ scenario, result }) => {
            const planName = scenario.label || '未命名方案'
            const parameters = scenarioParameters(scenario)
            const originalCraftDays = parameters.craftDays
            const effectiveCraftDays = result.effectiveCraftDays
            const reduced = originalCraftDays > 1 && effectiveCraftDays !== originalCraftDays
            return <tr key={scenario.id}>
              <th scope="row">
                <span className={styles.nameCell}>
                  <i className={styles.tierDot} style={{ background: scenarioColor(scenario.id) }} />
                  <input
                    className={styles.nameInput}
                    type="text"
                    value={scenario.label}
                    style={{ width: `${Math.max(2.5, Math.min(14, scenario.label.length + 0.8))}em` }}
                    aria-label="方案名称"
                    onChange={event => renameScenario(scenario.id, event.target.value)}
                  />
                </span>
              </th>
              <td>
                <span className={styles.craftCell}>
                  <span>{formatNumber(originalCraftDays)}</span>
                  <span className={styles.suffix}>天</span>
                  {reduced && <span className={styles.convertedDays}>→ {formatNumber(effectiveCraftDays)} 天</span>}
                </span>
              </td>
              <td>{formatNumber(parameters.yieldPerCraft)}</td>
              <td>{formatNumber(parameters.effectDays)}</td>
              <td>{Math.round(parameters.bonusPct)}%</td>
              <td className={styles.v2}>{percent(result.averageWuxing)}</td>
              <td>{percent(result.daysSavedPct)}</td>
              <td>{result.readingDays === null ? '—' : `${Math.round(result.readingDays)} 天`}</td>
              <td className={styles.rowAction}>
                <button
                  type="button"
                  className={styles.removeRow}
                  aria-label={`删除方案 ${planName}`}
                  onClick={() => removeScenario(scenario.id)}
                >删除</button>
              </td>
            </tr>
          })}
        </tbody>
      </table>
    </div>
    <div className={styles.tableActions}>
      <span className={styles.creatorTitle}>新建方案</span>
      <select
        className={styles.creatorSelect}
        aria-label="方案来源"
        value={draftSource}
        onChange={event => setDraftSource(event.target.value as WuxingDanSource)}
      >
        <option value="craft">自炼</option>
        <option value="buy">购买</option>
      </select>
      <select
        className={styles.creatorSelect}
        aria-label="丹药品阶"
        value={draftTier}
        onChange={event => setDraftTier(Number(event.target.value) as WuxingDanPillTier)}
      >
        {PILL_TIER_OPTIONS.map(option => <option key={option.tier} value={option.tier}>{option.label}</option>)}
      </select>
      <select
        className={styles.creatorSelect}
        aria-label="丹药品质"
        value={draftQuality}
        onChange={event => setDraftQuality(Number(event.target.value) as WuxingDanQuality)}
      >
        {PILL_QUALITY_OPTIONS.map(option => <option key={option.quality} value={option.quality}>{option.label}</option>)}
      </select>
      <button type="button" className={styles.addScenario} onClick={addScenario}>＋ 添加方案</button>
    </div>

    <div className={styles.formula} dangerouslySetInnerHTML={{ __html: craftFormula }} />
    <div className={styles.formula} dangerouslySetInnerHTML={{ __html: formula }} />

    <section className={styles.symbolSection} aria-labelledby="wuxing-dan-symbols">
      <h2 id="wuxing-dan-symbols" className={styles.sectionTitle}>符号说明</h2>
      <table className={styles.symbolTable}>
        <thead>
          <tr>
            <th scope="col">符号</th>
            <th scope="col">含义</th>
          </tr>
        </thead>
        <tbody>
          <tr><th scope="row"><var>v</var><sub>0</sub></th><td>已有悟性（范围 50–300；100 为基准读书速度，167 表示 167%）</td></tr>
          <tr><th scope="row"><var>r</var></th><td>累计减工期百分比（按 5% 一档，多级/多来源先相加）</td></tr>
          <tr><th scope="row"><var>t</var></th><td>单炉原炼制天数</td></tr>
          <tr><th scope="row"><var>t</var><sub>r</sub></th><td>减工期并取整后的实际炼制天数</td></tr>
          <tr><th scope="row"><var>n</var></th><td>单炉产量（颗）</td></tr>
          <tr><th scope="row"><var>m</var></th><td>每颗药效持续天数</td></tr>
          <tr><th scope="row"><var>v</var><sub>1</sub></th><td>额外增速（直接加在已有悟性上的百分点）</td></tr>
          <tr><th scope="row"><var>v</var><sub>2</sub></th><td>折算长期速度（把炼制不读书的时间摊平后）</td></tr>
          <tr><th scope="row"><var>D</var></th><td>读完原 1000 天读书量现在所需的天数</td></tr>
        </tbody>
      </table>
    </section>

    <p className={styles.note}>
      按 1000 天读书量比较各方案。新建方案按来源、品阶、品质组合：购买不占炼制时间（t=0、n=1，视为可连续购买）；自炼按工坊品阶工期 t=1/2/5/12/30 天、五品造诣与五品丹炉产量 n=6/6/6/5/3 颗，再按减工期规则取整（四舍五入 .5 进位且至少留 1 天，t≤1 不变）。
      每颗持续时间取对应品阶效果（30–90 天）；额外增速为品阶基础效果（8/15/25/30/35%）乘品质倍率（下 0.8、中 1、上 1.3、顶 1.6，四舍五入取整），品质不延长持续时间。方案可逐行删除，表格按 D 升序排列；顶部 v<sub>0</sub>、r 数值双击编辑，改动后即时重算并保存在当前浏览器。
    </p>

    <section className={styles.bathSection} aria-labelledby="herbal-bath-title">
      <div className={styles.bathHead}>
        <h2 id="herbal-bath-title" className={styles.sectionTitle}>炼体药浴</h2>
        <span className={styles.bathMeta}>{HERBAL_BATH_HERB_COUNT} 味药 · {HERBAL_BATH_DAYS} 天 · 单次增益</span>
      </div>
      <div className={styles.tableWrap}>
        <table className={styles.table} aria-label="炼体药浴单次增益表">
          <thead>
            <tr>
              <th scope="col">境界</th>
              <th scope="col">需求</th>
              {HERBAL_BATH_HERB_TIERS.map(tier => <th key={tier} scope="col">{tier} 品</th>)}
            </tr>
          </thead>
          <tbody>
            {HERBAL_BATH_ROWS.map(row => <tr key={row.id}>
              <th scope="row">{row.name}</th>
              <td>{formatChineseCompactNumber(row.requirement)}</td>
              {HERBAL_BATH_HERB_TIERS.map(tier => {
                const gain = row.gains[tier]
                return <td key={tier} className={gain === 0 ? styles.bathZero : undefined}>
                  {formatChineseCompactNumber(gain)}
                </td>
              })}
            </tr>)}
          </tbody>
        </table>
      </div>
      <p className={styles.bathNote}>
        一炉投三味药材，取三味中最低品阶结算；与当前境界同品或更高为全效，低一档为四分之一，再低无药力（记为 0，仍会消耗药材）。凡俗不能泡药浴，故不列入。
        单次泡 {HERBAL_BATH_DAYS} 天，表内取各境界第 10 层需求值（炼气 365，其余各境各层同值）；格内为默认基准下实际增益，保底按本境灵地池 × 月吸取 15% × 10/30 天 × 2 计算，不含悟性、功法、心境、洞府、法宝、难度等额外倍率。炼体进度已追平当前境界时需先突破才能再泡。
      </p>
    </section>

    <section className={styles.bodyPillSection} aria-labelledby="body-pill-title">
      <div className={styles.bathHead}>
        <h2 id="body-pill-title" className={styles.sectionTitle}>炼体丹药</h2>
        <span className={styles.bathMeta}>2–5 品 · 单颗炼体进度</span>
      </div>
      <div className={styles.tableWrap}>
        <table className={styles.table} aria-label="炼体丹药单颗进度与炼制时间表">
          <thead>
            <tr>
              <th scope="col">丹药</th>
              <th scope="col">基础药力</th>
              <th scope="col">炼制（天）</th>
              {PILL_QUALITY_OPTIONS.map(option => (
                <th key={option.quality} scope="col">
                  {option.label.slice(0, 1)}
                  <span>×{option.effectFactor}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {BODY_PILL_ROWS.map(row => (
              <tr key={row.tier}>
                <th scope="row">{row.label} {row.name}</th>
                <td>{formatChineseCompactNumber(row.baseGain)}</td>
                <td>{row.craftDays}</td>
                {PILL_QUALITY_OPTIONS.map(option => (
                  <td key={option.quality}>{formatChineseCompactNumber(row.gains[option.quality])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className={styles.bathNote}>
        炼体进度丹只有二至五品：二品锻骨丹 260、三品淬髓丹 1000、四品铸身丹 3200、五品太虚锻体丹 1万；一品没有对应炼体丹，炼制需 1 天。
        品质倍率下 0.8、中 1、上 1.3、顶 1.6，作用于药力后四舍五入；表内是丹药品阶不高于当前炼体境界时的全额单颗进度，默认难度与先天药力倍率均为 1，且服用结算不另乘悟性。
        若丹药品阶高于当前炼体进度所在境界，会按修为丹同阶药力（一品 50、二品 260、三品 1000、四品 3200、五品 1万）以“本境基数 ÷ 丹药品阶基数”折算：炼气时吃二至五品都只按 50 计，筑基时都按 260 计，金丹时二品仍 260、三至五品按 1000 计（再乘品质倍率），以此类推，化神及以上不再折减。炼体进度追平当前境界上限后需先突破才能继续服丹。
      </p>
    </section>
  </main>
}
