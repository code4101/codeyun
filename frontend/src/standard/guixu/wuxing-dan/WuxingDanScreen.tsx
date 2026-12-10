import katex from 'katex'
import 'katex/dist/katex.min.css'
import React, { useEffect, useMemo, useState } from 'react'
import styles from './wuxing-dan.module.css'
import {
  bestTierRanges,
  computeTier,
  defaultConfig,
  loadConfig,
  saveConfig,
  type WuxingDanConfig,
  type WuxingDanTier,
} from './wuxingDan'

const tierLabels = ['一品', '二品', '三品', '四品', '五品']
const tierColors = ['#c25b6b', '#d99a2b', '#2aa889', '#4f7cff', '#8a63d2']

// 5960 以上恒为一品，再高的值没有新的最优区间；滑块到 6000 为止。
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

export default function WuxingDanScreen() {
  const [config, setConfig] = useState<WuxingDanConfig>(loadConfig)

  useEffect(() => { saveConfig(config) }, [config])

  const results = useMemo(
    () => config.tiers.map(tier => computeTier(config.baseWuxing, tier)),
    [config],
  )

  const bestIndex = useMemo(() => {
    let best = -1
    results.forEach((result, index) => {
      if (result.averageWuxing === null) return
      if (best < 0 || result.averageWuxing > (results[best].averageWuxing ?? -Infinity)) best = index
    })
    return best
  }, [results])

  const bestRanges = useMemo(() => bestTierRanges(config.tiers), [config.tiers])
  const best = bestIndex >= 0 ? results[bestIndex] : null
  const activeColor = bestIndex >= 0 ? tierColors[bestIndex] : undefined

  const segments = useMemo(() => bestRanges.map(range => {
    const from = sliderPosition(Math.max(SLIDER_MIN, range.from))
    const to = range.to === null ? SLIDER_STEPS : sliderPosition(range.to)
    return {
      tierIndex: range.tierIndex,
      left: Math.min(from, to) / SLIDER_STEPS * 100,
      width: Math.max(0, Math.abs(to - from)) / SLIDER_STEPS * 100,
    }
  }), [bestRanges])

  const formula = useMemo(() => katex.renderToString(
    String.raw`v_2 = \frac{n\,m\,(v_0 + v_1)}{t + n\,m}`,
    { displayMode: true, throwOnError: false },
  ), [])

  function updateTier(index: number, patch: Partial<WuxingDanTier>) {
    setConfig(previous => ({
      ...previous,
      tiers: previous.tiers.map((tier, tierIndex) => tierIndex === index ? { ...tier, ...patch } : tier),
    }))
  }

  return <main className={styles.page}>
    <header className={styles.head}>
      <h1>悟性丹效益</h1>
      <button type="button" className={styles.reset} onClick={() => setConfig(defaultConfig())}>恢复默认</button>
    </header>
    <p className={styles.intro}>
      悟性就是读书速度。炼丹的 t 天读不了书，摊进整轮后得到长期速度 v2，和 v0 直接比。
    </p>

    <section className={styles.controls} aria-label="基础参数">
      <div className={styles.v0Row}>
        <span className={styles.v0Label}>平时速度 v0</span>
        <NumberField
          value={config.baseWuxing}
          label="平时悟性速度"
          suffix="%"
          onChange={value => setConfig(previous => ({ ...previous, baseWuxing: value }))}
        />
        {best && best.averageWuxing !== null && <span className={styles.bestNow}>
          <i className={styles.bestDot} style={{ background: activeColor }} />
          {tierLabels[bestIndex]} · v2 {Math.round(best.averageWuxing)}%
        </span>}
      </div>
      <div className={styles.sliderRow}>
        <span className={styles.sliderEnd}>1</span>
        <div className={styles.sliderTrackWrap}>
          <div className={styles.sliderTrack} aria-hidden="true">
            {segments.map((segment, index) => <span
              key={`segment-${index}`}
              className={styles.segment}
              style={{ left: `${segment.left}%`, width: `${segment.width}%`, background: tierColors[segment.tierIndex] }}
            />)}
          </div>
          <input
            type="range"
            className={styles.slider}
            min={0}
            max={SLIDER_STEPS}
            step={1}
            value={sliderPosition(config.baseWuxing)}
            aria-label="拖动调整平时速度 v0"
            style={{ '--active': activeColor } as React.CSSProperties}
            onChange={event => setConfig(previous => ({ ...previous, baseWuxing: sliderValue(Number(event.target.value)) }))}
          />
        </div>
        <span className={styles.sliderEnd}>6000+</span>
      </div>
      <div className={styles.legend} aria-label="各品级最优区间">
        {segments.map((segment, index) => <span key={`legend-${index}`} className={styles.legendItem}>
          <i className={styles.legendDot} style={{ background: tierColors[segment.tierIndex] }} />
          {tierLabels[segment.tierIndex]}
        </span>)}
      </div>
    </section>

    <div className={styles.tableWrap}>
      <table className={styles.table} aria-label="悟性丹效益计算表">
        <thead>
          <tr>
            <th scope="col">品级</th>
            <th scope="col">炼制 t <span>天</span></th>
            <th scope="col">产量 n <span>颗</span></th>
            <th scope="col">持续 m <span>天</span></th>
            <th scope="col">额外增速 v1 <span>点</span></th>
            <th scope="col">折算速度 v2</th>
          </tr>
        </thead>
        <tbody>
          {config.tiers.map((tier, index) => {
            const result = results[index]
            const isBest = index === bestIndex
            return <tr key={tierLabels[index]}>
              <th scope="row">
                {tierLabels[index]}
                {isBest && <span className={styles.bestTag}>最优</span>}
              </th>
              <td><NumberField value={tier.craftDays} label={`${tierLabels[index]}炼制天数`}
                onChange={value => updateTier(index, { craftDays: value })} /></td>
              <td><NumberField value={tier.yieldPerCraft} label={`${tierLabels[index]}单次产量`}
                onChange={value => updateTier(index, { yieldPerCraft: value })} /></td>
              <td><NumberField value={tier.effectDays} label={`${tierLabels[index]}每颗持续天数`}
                onChange={value => updateTier(index, { effectDays: value })} /></td>
              <td><NumberField value={tier.bonusPct} label={`${tierLabels[index]}额外增速`}
                onChange={value => updateTier(index, { bonusPct: value })} /></td>
              <td className={styles.v2}>
                {result.averageWuxing === null ? '—' : `${Math.round(result.averageWuxing)}%`}
              </td>
            </tr>
          })}
        </tbody>
      </table>
    </div>

    <div className={styles.formula} dangerouslySetInnerHTML={{ __html: formula }} />
    <p className={styles.note}>
      v<sub>0</sub> 平时速度，t 炼制天数，n 单次产量，m 每颗持续天数，v<sub>1</sub> 额外增速，v<sub>2</sub> 折算长期速度。
      前提：炼完即读、药效不浪费、各品级独立。改动即时重算，并保存在当前浏览器。
    </p>
  </main>
}
