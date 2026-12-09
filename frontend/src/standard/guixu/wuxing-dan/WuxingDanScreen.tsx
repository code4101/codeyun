import React, { useEffect, useMemo, useState } from 'react'
import styles from './wuxing-dan.module.css'
import {
  bestTierRanges,
  computeTier,
  defaultConfig,
  formatNumber,
  loadConfig,
  saveConfig,
  type WuxingDanBestRange,
  type WuxingDanConfig,
  type WuxingDanTier,
} from './wuxingDan'

const tierLabels = ['一品', '二品', '三品', '四品', '五品']

// 悟性跨越 1–10000，滑块用对数刻度：低值段一格约 0.5 点，高值段自动放宽。
const SLIDER_STEPS = 1000
const SLIDER_MIN = 1
const SLIDER_MAX = 10000

function sliderPosition(value: number): number {
  if (!Number.isFinite(value) || value <= SLIDER_MIN) return 0
  if (value >= SLIDER_MAX) return SLIDER_STEPS
  return Math.round(Math.log(value / SLIDER_MIN) / Math.log(SLIDER_MAX / SLIDER_MIN) * SLIDER_STEPS)
}

function sliderValue(position: number): number {
  return Math.round(SLIDER_MIN * Math.pow(SLIDER_MAX / SLIDER_MIN, position / SLIDER_STEPS))
}

function describeRange(range: WuxingDanBestRange): string {
  const label = tierLabels[range.tierIndex]
  const digits = (value: number) => value >= 1000 ? 0 : 1
  if (range.from <= 0 && range.to !== null) return `v0 < ${formatNumber(range.to, digits(range.to))}：${label}`
  if (range.to === null) return `v0 > ${formatNumber(range.from, digits(range.from))}：${label}`
  return `${formatNumber(range.from, 0)}–${formatNumber(range.to, 0)}：${label}`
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

  function updateTier(index: number, patch: Partial<WuxingDanTier>) {
    setConfig(previous => ({
      ...previous,
      tiers: previous.tiers.map((tier, tierIndex) => tierIndex === index ? { ...tier, ...patch } : tier),
    }))
  }

  const bestRanges = useMemo(() => bestTierRanges(config.tiers), [config.tiers])
  const best = bestIndex >= 0 ? results[bestIndex] : null

  return <main className={styles.page}>
    <header className={styles.head}>
      <div>
        <h1>悟性丹效益</h1>
        <p className={styles.intro}>
          悟性就是读书速度，平时记作 v0。丹药在 m 天里把速度提到 v0 + v1，但炼一炉要占掉 t 天、这几天读不了书。
          把炼丹时间摊进整轮，折算出长期实际速度 v2，再和 v0 比就清楚了。
        </p>
      </div>
      <button type="button" className={styles.reset} onClick={() => setConfig(defaultConfig())}>恢复默认</button>
    </header>

    <section className={styles.baseBar} aria-label="基础参数">
      <span className={styles.baseLabel}>平时速度 v0</span>
      <NumberField
        value={config.baseWuxing}
        label="平时悟性速度"
        suffix="%"
        onChange={value => setConfig(previous => ({ ...previous, baseWuxing: value }))}
      />
      <span className={styles.baseHint}>不吃药时的读书速度；167 就填 167。</span>
      {best && best.averageWuxing !== null && <span className={styles.bestLine}>
        当前最优：<b>{tierLabels[bestIndex]}</b>，折算速度 v2 = {formatNumber(best.averageWuxing)}%
        （{best.gainPoints! >= 0 ? '+' : ''}{formatNumber(best.gainPoints!, 1)}）
      </span>}
    </section>

    <section className={styles.sliderBar} aria-label="拖动平时速度">
      <span className={styles.sliderScale}>1</span>
      <input
        type="range"
        className={styles.slider}
        min={0}
        max={SLIDER_STEPS}
        step={1}
        value={sliderPosition(config.baseWuxing)}
        aria-label="拖动调整平时速度 v0"
        onChange={event => setConfig(previous => ({ ...previous, baseWuxing: sliderValue(Number(event.target.value)) }))}
      />
      <span className={styles.sliderScale}>10000</span>
    </section>

    {bestRanges.length > 0 && <p className={styles.switches}>
      <b>最优随 v0 变化：</b>{bestRanges.map(describeRange).join('；')}
      <span className={styles.switchesHint}>切换点按当前数值实时算出</span>
    </p>}

    <div className={styles.tableWrap}>
      <table className={styles.table} aria-label="悟性丹效益计算表">
        <thead>
          <tr>
            <th scope="col">品级</th>
            <th scope="col">炼制 t<span>天/炉</span></th>
            <th scope="col">产量 n<span>颗/炉</span></th>
            <th scope="col">持续 m<span>天/颗</span></th>
            <th scope="col">额外增速 v1<span>百分点</span></th>
            <th scope="col">药效覆盖 n·m<span>天</span></th>
            <th scope="col">一轮耗时 t+n·m<span>天</span></th>
            <th scope="col">药效期速度 v0+v1</th>
            <th scope="col">折算速度 v2<span>长期平均</span></th>
          </tr>
        </thead>
        <tbody>
          {config.tiers.map((tier, index) => {
            const result = results[index]
            const isBest = index === bestIndex
            return <tr key={tierLabels[index]} className={isBest ? styles.bestRow : undefined}>
              <th scope="row">
                {tierLabels[index]}
                {isBest && <span className={styles.badge}>最优</span>}
              </th>
              <td><NumberField value={tier.craftDays} label={`${tierLabels[index]}炼制天数`}
                onChange={value => updateTier(index, { craftDays: value })} /></td>
              <td><NumberField value={tier.yieldPerCraft} label={`${tierLabels[index]}单次产量`}
                onChange={value => updateTier(index, { yieldPerCraft: value })} /></td>
              <td><NumberField value={tier.effectDays} label={`${tierLabels[index]}每颗持续天数`}
                onChange={value => updateTier(index, { effectDays: value })} /></td>
              <td><NumberField value={tier.bonusPct} label={`${tierLabels[index]}额外增速`}
                suffix="%" onChange={value => updateTier(index, { bonusPct: value })} /></td>
              <td className={styles.computed}>{formatNumber(result.coverageDays)}</td>
              <td className={styles.computed}>{formatNumber(result.cycleDays)}</td>
              <td className={styles.computed}>{formatNumber(result.effectiveWuxing)}%</td>
              <td className={styles.factor}>
                {result.averageWuxing === null
                  ? '—'
                  : <>{formatNumber(result.averageWuxing)}%<span className={styles.percent}>
                    {result.gainPoints! >= 0 ? '+' : ''}{formatNumber(result.gainPoints!, 1)} 点
                  </span></>}
              </td>
            </tr>
          })}
        </tbody>
      </table>
    </div>

    <section className={styles.formula} aria-label="计算方式">
      <h2>怎么算的</h2>
      <p>药效覆盖天数 = 产量 n × 每颗持续 m</p>
      <p>一轮总耗时 = 炼制 t + 药效覆盖 n·m（炼丹的 t 天读不了书，速度按 0 计）</p>
      <p><b>折算速度 v2 = n·m × (v0 + v1) ÷ (t + n·m)</b></p>
      <p className={styles.assumption}>
        v2 和 v0 是同一个量纲，直接比大小：v2 越高越好，比 v0 高出多少点就是长期净赚多少。
        前提是炼完立刻接着读、药效不浪费、每轮之间不空窗。各品级独立计算，改动任何数字都会即时重算，并保存在当前浏览器。
      </p>
    </section>
  </main>
}
