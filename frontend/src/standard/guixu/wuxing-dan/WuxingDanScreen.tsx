import katex from 'katex'
import 'katex/dist/katex.min.css'
import React, { useEffect, useMemo, useState } from 'react'
import styles from './wuxing-dan.module.css'
import {
  bestScenarioRanges,
  defaultConfig,
  formatNumber,
  loadConfig,
  rankScenarios,
  saveConfig,
  SCENARIOS,
  type WuxingDanConfig,
} from './wuxingDan'

const scenarioColors: Record<string, string> = {
  'buy-2-mid': '#d99a2b',
  'buy-3-mid': '#2aa889',
  'craft-3-top': '#4f7cff',
  'craft-4-mid': '#8a63d2',
  'craft-4-upper': '#c25b6b',
  'craft-4-top': '#1f8f7a',
}

// 平时悟性超过约 1055 后恒为买三品中阶最优；滑块到 6000 为止。
const SLIDER_STEPS = 1000
const SLIDER_MIN = 1
const SLIDER_MAX = 6000

// 平方刻度：低值段留出足够精度，同时让高值段的几个区间仍有可见宽度。
function sliderPosition(value: number): number {
  if (!Number.isFinite(value) || value <= SLIDER_MIN) return 0
  if (value >= SLIDER_MAX) return SLIDER_STEPS
  return Math.round(Math.sqrt((value - SLIDER_MIN) / (SLIDER_MAX - SLIDER_MIN)) * SLIDER_STEPS)
}

function sliderValue(position: number): number {
  const ratio = position / SLIDER_STEPS
  return Math.round(SLIDER_MIN + (SLIDER_MAX - SLIDER_MIN) * ratio * ratio)
}

function numberFromInput(raw: string): number {
  if (raw.trim() === '') return 0
  const value = Number(raw)
  return Number.isFinite(value) ? value : 0
}

function NumberField(props: {
  value: number
  label: string
  onChange: (value: number) => void
  suffix?: string
}) {
  return <label className={styles.field}>
    <input
      type="number"
      inputMode="decimal"
      min={0}
      step={1}
      value={props.value}
      aria-label={props.label}
      onFocus={event => event.currentTarget.select()}
      onChange={event => props.onChange(numberFromInput(event.target.value))}
    />
    {props.suffix && <span className={styles.suffix}>{props.suffix}</span>}
  </label>
}

function scenarioColor(id: string): string {
  return scenarioColors[id] ?? '#888'
}

function percent(value: number | null, digits = 1): string {
  return value === null ? '—' : `${value.toFixed(digits)}%`
}

export default function WuxingDanScreen() {
  const [config, setConfig] = useState<WuxingDanConfig>(loadConfig)

  useEffect(() => { saveConfig(config) }, [config])

  const ranked = useMemo(
    () => rankScenarios(config.baseWuxing, config.craftDaysReductionPct),
    [config.baseWuxing, config.craftDaysReductionPct],
  )
  const fastest = ranked[0] ?? null
  const fastestColor = fastest ? scenarioColor(fastest.scenario.id) : undefined

  const bestRanges = useMemo(
    () => bestScenarioRanges(SCENARIOS, config.craftDaysReductionPct),
    [config.craftDaysReductionPct],
  )
  const segments = useMemo(() => bestRanges.map(range => {
    const from = sliderPosition(Math.max(SLIDER_MIN, range.from))
    const to = range.to === null ? SLIDER_STEPS : sliderPosition(range.to)
    return {
      scenario: SCENARIOS[range.scenarioIndex],
      left: Math.min(from, to) / SLIDER_STEPS * 100,
      width: Math.max(0, Math.abs(to - from)) / SLIDER_STEPS * 100,
    }
  }), [bestRanges])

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
    <p className={styles.intro}>
      按 1000 天读书量比较几种方案，变量是平时悟性 v<sub>0</sub> 和累计减工期 r；买丹视为无限供应，自炼按一轮炼制加药效覆盖摊平。
    </p>

    <section className={styles.controls} aria-label="基础参数">
      <div className={styles.v0Row}>
        <span className={styles.v0Label}>平时悟性 v<sub>0</sub></span>
        <NumberField
          value={config.baseWuxing}
          label="平时悟性"
          suffix="%"
          onChange={value => setConfig(previous => ({ ...previous, baseWuxing: value }))}
        />
        <span className={styles.v0Label}>减工期 r</span>
        <NumberField
          value={config.craftDaysReductionPct}
          label="减工期百分比"
          suffix="%"
          onChange={value => setConfig(previous => ({ ...previous, craftDaysReductionPct: value }))}
        />
        {fastest && fastest.result.readingDays !== null && <span className={styles.bestNow}>
          <i className={styles.bestDot} style={{ background: fastestColor }} />
          最快 {fastest.scenario.label} · {Math.round(fastest.result.readingDays)} 天
        </span>}
      </div>
      <div className={styles.sliderRow}>
        <span className={styles.sliderEnd}>1</span>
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
            aria-label="拖动调整平时悟性"
            style={{ '--active': fastestColor } as React.CSSProperties}
            onChange={event => setConfig(previous => ({ ...previous, baseWuxing: sliderValue(Number(event.target.value)) }))}
          />
        </div>
        <span className={styles.sliderEnd}>6000+</span>
      </div>
    </section>

    <div className={styles.tableWrap}>
      <table className={styles.table} aria-label="悟性丹时间效益对比表">
        <thead>
          <tr>
            <th scope="col">方案</th>
            <th scope="col">炼制 t</th>
            <th scope="col">额外增速 v<sub>1</sub></th>
            <th scope="col">折算速度 v<sub>2</sub></th>
            <th scope="col">节省时间</th>
            <th scope="col">原 1000 天现需</th>
          </tr>
        </thead>
        <tbody>
          {ranked.map(({ scenario, result }, index) => {
            const isFastest = index === 0 && result.readingDays !== null
            const originalCraftDays = scenario.tier.craftDays
            const effectiveCraftDays = result.effectiveCraftDays
            return <tr key={scenario.id}>
              <th scope="row">
                <i className={styles.tierDot} style={{ background: scenarioColor(scenario.id) }} />
                {scenario.label}
                {isFastest && <span className={styles.bestTag}>最快</span>}
              </th>
              <td>
                {originalCraftDays <= 0
                  ? '—'
                  : effectiveCraftDays !== originalCraftDays
                    ? `${formatNumber(originalCraftDays)}→${formatNumber(effectiveCraftDays)} 天`
                    : `${formatNumber(effectiveCraftDays)} 天`}
              </td>
              <td>+{formatNumber(scenario.tier.bonusPct)}</td>
              <td className={styles.v2}>{percent(result.averageWuxing)}</td>
              <td>{percent(result.daysSavedPct)}</td>
              <td>{result.readingDays === null ? '—' : `${Math.round(result.readingDays)} 天`}</td>
            </tr>
          })}
        </tbody>
      </table>
    </div>

    <div className={styles.formula} dangerouslySetInnerHTML={{ __html: craftFormula }} />
    <div className={styles.formula} dangerouslySetInnerHTML={{ __html: formula }} />
    <p className={styles.note}>
      v<sub>0</sub> 平时悟性，r 为累计减工期（多级/多来源先相加），t 原炼制天数，t<sub>r</sub> 实际炼制天数，n 单次产量，m 每颗持续天数，v<sub>1</sub> 额外增速，v<sub>2</sub> 折算长期速度，D 是读完原 1000 天读书量所需天数。
      减工期只作用于单炉炼制天数：四舍五入（.5 进位）且至少留 1 天，t≤1 不变，药效覆盖 n·m 不缩；如 5 天减 25% 为 4 天、12 天减 25% 为 9 天。
      买丹不占炼制时间，折算速度就是 v<sub>0</sub> + v<sub>1</sub>；自炼的 t<sub>r</sub> 天不读书，药效期按 v<sub>0</sub> + v<sub>1</sub> 读，整轮摊平得到 v<sub>2</sub>。
      表格按 D 升序排列，改动 v<sub>0</sub> 或 r 即时重算并保存在当前浏览器。
    </p>
  </main>
}
