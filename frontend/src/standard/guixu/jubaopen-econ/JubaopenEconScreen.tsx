import katex from 'katex'
import 'katex/dist/katex.min.css'
import React, { useEffect, useMemo, useState } from 'react'
import styles from './jubaopen-econ.module.css'
import {
  BASIN_STONE_MULTIPLIER,
  BASIN_STONE_ROWS,
  bestRow,
  compareRealms,
  computeResults,
  defaultConfig,
  DIFFICULTIES,
  effectiveTargetTier,
  formatMonths,
  formatStones,
  loadConfig,
  maxTargetTier,
  REALM_BASIN_BASE,
  REALMS,
  realmCeiling,
  realmOf,
  saveConfig,
  TIER_COLORS,
  TIER_LABELS,
  type DifficultyId,
  type JubaopenEconConfig,
  type RealmId,
  type TierParams,
} from './jubaopenEcon'

const FORMULA = katex.renderToString(
  String.raw`\text{月均净收益}=\frac{p\,V_T-n\,c_s}{\max\left(\frac{n\,d_s}{D},\ \frac{n-1}{B}\right)}`,
  { displayMode: true, throwOnError: false },
)

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

function NumberField({
  label,
  value,
  min,
  max,
  suffix,
  onChange,
}: {
  label: string
  value: number
  min: number
  max: number
  suffix?: string
  onChange: (value: number) => void
}) {
  return <label className={styles.field}>
    <span className={styles.fieldLabel}>{label}</span>
    <input
      type="number"
      inputMode="numeric"
      min={min}
      max={max}
      value={value}
      onFocus={event => event.currentTarget.select()}
      onChange={event => {
        const next = Number(event.target.value)
        if (Number.isFinite(next)) onChange(clamp(next, min, max))
      }}
    />
    {suffix && <span className={styles.suffix}>{suffix}</span>}
  </label>
}

function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: Array<{ value: T; label: string }>
  onChange: (value: T) => void
}) {
  return <div className={styles.segment} role="group" aria-label={label}>
    {options.map(option => <button
      key={option.value}
      type="button"
      className={option.value === value ? styles.segmentActive : undefined}
      aria-pressed={option.value === value}
      onClick={() => onChange(option.value)}
    >
      {option.label}
    </button>)}
  </div>
}

function TableNumber({
  label,
  value,
  onChange,
}: {
  label: string
  value: number
  onChange: (value: number) => void
}) {
  return <input
    className={styles.tableInput}
    type="number"
    inputMode="decimal"
    min={0}
    value={value}
    aria-label={label}
    onFocus={event => event.currentTarget.select()}
    onChange={event => {
      const next = Number(event.target.value)
      onChange(Number.isFinite(next) ? Math.max(0, next) : 0)
    }}
  />
}

export default function JubaopenEconScreen() {
  const [config, setConfig] = useState<JubaopenEconConfig>(loadConfig)

  useEffect(() => { saveConfig(config) }, [config])

  const results = useMemo(() => computeResults(config), [config])
  const best = useMemo(() => bestRow(results), [results])
  const comparisons = useMemo(() => compareRealms(config), [config])
  const realm = realmOf(config)
  const ceiling = realmCeiling(realm)
  const target = effectiveTargetTier(config)
  const maxTarget = maxTargetTier(config)

  function update(patch: Partial<JubaopenEconConfig>) {
    setConfig(previous => ({ ...previous, ...patch }))
  }

  function setRealm(id: RealmId) {
    setConfig(previous => {
      const nextRealm = REALMS.find(item => item.id === id) ?? REALMS[0]
      const cap = Math.max(2, Math.min(5, nextRealm.rank + 1))
      const oldDefault = REALM_BASIN_BASE[previous.realm]
      const basinBase = previous.basinBase === oldDefault ? REALM_BASIN_BASE[id] : previous.basinBase
      return { ...previous, realm: id, targetTier: Math.min(previous.targetTier, cap), basinBase }
    })
  }

  function setTier(index: number, patch: Partial<TierParams>) {
    setConfig(previous => ({
      ...previous,
      tiers: previous.tiers.map((tier, tierIndex) => tierIndex === index ? { ...tier, ...patch } : tier),
    }))
  }

  const feedLabel = ceiling.feedCap > 0 ? TIER_LABELS[Math.min(ceiling.feedCap, 5) - 1] : null
  const inputLabel = ceiling.input > 0 ? TIER_LABELS[ceiling.input - 1] : null
  const outputLabel = ceiling.output > 0 ? TIER_LABELS[ceiling.output - 1] : null
  const intro = ceiling.output === 0
    ? '当前境界放不了任何品级，换到炼气以上再看。'
    : realm.rank >= 5
      ? `同品两件、一月一合。${realm.name}可放${feedLabel}，但五品没有六品产物；实用链是${inputLabel} → ${outputLabel}，五品封顶。按当前难度期望售价，整周期摊到每月。`
      : `同品两件、一月一合。${realm.name}可放${inputLabel} → 最高出${outputLabel}${realm.rank === 4 ? '，五品链从这里才成立' : ''}；按当前难度期望售价，整周期摊到每月。`

  const bestOver = best ? Math.round(best.netOverBasin) : 0

  return <main className={styles.page}>
    <header className={styles.head}>
      <h1>聚宝盆合成收益</h1>
      <button type="button" className={styles.reset} onClick={() => setConfig(defaultConfig())}>恢复默认</button>
    </header>
    <p className={styles.intro}>{intro}</p>

    <section className={styles.controls} aria-label="参数">
      <div className={styles.controlRow}>
        <label className={styles.control}>
          <span>境界</span>
          <select value={config.realm} onChange={event => setRealm(event.target.value as RealmId)}>
            {REALMS.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        <label className={styles.control}>
          <span>目标</span>
          <select
            value={target}
            disabled={maxTarget < 2}
            onChange={event => update({ targetTier: Number(event.target.value) })}
          >
            {TIER_LABELS.map((label, index) => {
              const tier = index + 1
              return <option key={label} value={tier} disabled={tier < 2 || tier > maxTarget}>{label}</option>
            })}
          </select>
        </label>
        <div className={styles.control}>
          <span>底料</span>
          <Segmented
            label="底料来源"
            value={config.source}
            options={[{ value: 'craft', label: '自炼' }, { value: 'buy', label: '购买' }]}
            onChange={source => update({ source })}
          />
        </div>
        {config.source === 'craft' && <>
          <div className={styles.control}>
            <span>投料</span>
            <Segmented
              label="投料方式"
              value={config.materialMode}
              options={[{ value: 'full', label: '全主料' }, { value: 'mixed', label: '3主+3辅' }]}
              onChange={materialMode => update({ materialMode })}
            />
          </div>
          <label className={styles.control}>
            <span>自炼上限</span>
            <select value={config.craftCap} onChange={event => update({ craftCap: Number(event.target.value) })}>
              {TIER_LABELS.map((label, index) => <option key={label} value={index + 1}>{label}</option>)}
            </select>
          </label>
        </>}
      </div>
      <div className={styles.controlRow}>
        <label className={styles.control}>
          <span>难度</span>
          <select value={config.difficulty} onChange={event => update({ difficulty: event.target.value as DifficultyId })}>
            {DIFFICULTIES.map(item => <option key={item.id} value={item.id}>{item.name} {item.sellPct}%</option>)}
          </select>
        </label>
        <label className={styles.control}>
          <span>灵石基准</span>
          <input
            type="number"
            inputMode="numeric"
            min={0}
            max={10000}
            value={config.basinBase}
            aria-label="灵石基准"
            onFocus={event => event.currentTarget.select()}
            onChange={event => {
              const next = Number(event.target.value)
              if (Number.isFinite(next)) update({ basinBase: clamp(Math.round(next), 0, 10000) })
            }}
          />
          <span className={styles.unit}>石/月</span>
        </label>
        <label className={styles.check}>
          <input type="checkbox" checked={config.appraised} onChange={event => update({ appraised: event.target.checked })} />
          {config.appraised ? '已鉴定' : '未鉴定（售价减半）'}
        </label>
      </div>
    </section>

    <div className={styles.analysis}>
      <section className={styles.resultsSection} aria-label="各起步品级">
        <div className={styles.sectionHead}>
          <h2>各起步品级</h2>
          {best && <p className={styles.bestLine}>
            <i className={styles.bestDot} style={{ background: TIER_COLORS[best.startTier - 1] }} />
            <span>{best.direct ? '直接炼' : `${TIER_LABELS[best.startTier - 1]}起步`}{bestOver >= 0 ? ' · 最优' : ' · 相对最好'}</span>
            <b className={bestOver < 0 ? styles.loss : undefined} style={bestOver >= 0 ? { color: TIER_COLORS[best.startTier - 1] } : undefined}>
              月均净收益 {formatStones(best.netPerMonth)} 石
            </b>
          </p>}
        </div>
        {results.length === 0
          ? <p className={styles.empty}>当前境界或自炼上限下没有可分析的起步品级。</p>
          : <>
        <div className={styles.tableWrap}>
          <table className={styles.table} aria-label="聚宝盆合成收益">
            <thead>
              <tr>
                <th scope="col">起步品级</th>
                <th scope="col">底料<span>件</span></th>
                <th scope="col">合成<span>次</span></th>
                <th scope="col">材料成本<span>石</span></th>
                <th scope="col">炼器/聚宝<span>月</span></th>
                <th scope="col">月均净收益<span>石</span></th>
              </tr>
            </thead>
            <tbody>
              {results.map(row => {
                const tierIndex = row.startTier - 1
                const isBest = row === best
                const color = TIER_COLORS[tierIndex]
                const over = Math.round(row.netOverBasin)
                const craftDominant = row.craftMonths > row.mergeMonths
                return <tr key={row.key}>
                  <th scope="row">
                    <i className={styles.tierDot} style={{ background: color }} />
                    {row.direct ? '直接炼' : TIER_LABELS[tierIndex]}
                  </th>
                  <td>{row.baseItems}</td>
                  <td>{row.merges}</td>
                  <td>{formatStones(row.cost)}</td>
                  <td>
                    <span className={styles.cycle}>
                      <span className={craftDominant ? styles.dominant : undefined}>{formatMonths(row.craftMonths)}</span>
                      {' / '}
                      {row.merges > 0
                        ? <span className={craftDominant ? undefined : styles.dominant}>{formatMonths(row.mergeMonths)}</span>
                        : '—'}
                    </span>
                  </td>
                  <td>
                    <span
                      className={`${styles.money}${isBest && over < 0 && row.merges > 0 ? ` ${styles.loss}` : ''}`}
                      style={isBest && over >= 0 ? { color } : undefined}
                    >
                      {row.feasible ? formatStones(row.netPerMonth) : '—'}
                    </span>
                  </td>
                </tr>
              })}
            </tbody>
          </table>
        </div>

        {results.some(row => !row.feasible) && <p className={styles.warn}>
          单件炼制天数超过每月生产日上限，这些起步品级无法排产，已记作 —。
        </p>}
        {results.some(row => row.bottleneck === 'craft') && <p className={styles.warn}>
          周期取炼器月数与聚宝月数的较大值，加粗为瓶颈；炼器跟不上时盆子会闲置，收益已按实际排产折算。
        </p>}
          </>}
      </section>

      <section className={styles.realmSection} aria-label="境界上限与收益">
        <div className={styles.sectionHead}>
          <h2>境界上限</h2>
        </div>
      <div className={styles.tableWrap}>
        <table className={styles.realmTable} aria-label="各境界聚宝盆上限与收益">
          <thead>
            <tr>
              <th scope="col">境界</th>
              <th scope="col">可放→出</th>
              <th scope="col">最优起步</th>
              <th scope="col">月均净收益</th>
              <th scope="col">比灵石</th>
            </tr>
          </thead>
          <tbody>
            {comparisons.map(item => {
              const active = item.realm.id === (realm.rank >= 5 ? 'huashen' : config.realm)
              const rowBest = item.best
              const over = rowBest ? Math.round(rowBest.netOverBasin) : 0
              return <tr key={item.realm.id} className={active ? styles.realmActive : undefined}>
                <th scope="row">
                  {item.realm.name}{item.realm.rank >= 5 ? '+' : ''}
                  {item.realm.id === 'yuanying' && <span className={styles.unlockTag}>五品链</span>}
                </th>
                <td>{item.ceiling.input} → {item.ceiling.output}</td>
                <td>{rowBest ? (rowBest.direct ? '直接炼' : `${TIER_LABELS[rowBest.startTier - 1]}起`) : '—'}</td>
                <td>{rowBest ? formatStones(rowBest.netPerMonth) : '—'}</td>
                <td className={rowBest && over < 0 ? styles.loss : rowBest ? styles.positive : undefined}>
                  {rowBest ? `${over >= 0 ? '+' : '−'}${formatStones(Math.abs(over))}` : '—'}
                </td>
              </tr>
            })}
          </tbody>
        </table>
      </div>
      </section>
    </div>

    <section className={styles.stoneSection} aria-label="聚宝盆放灵石">
      <div className={styles.sectionHead}>
        <h2>聚宝盆放灵石</h2>
      </div>
      <div className={styles.tableWrap}>
        <table className={styles.stoneTable} aria-label="各境界聚宝盆灵石收益">
          <thead>
            <tr>
              <th scope="col">境界</th>
              <th scope="col">放入灵石</th>
              <th scope="col">次月返还</th>
            </tr>
          </thead>
          <tbody>
            {BASIN_STONE_ROWS.map(row => <tr key={row.realm}>
              <th scope="row">
                {row.realm}
                {row.fallback && <span className={styles.fallbackMark}>*</span>}
              </th>
              <td>{formatStones(row.deposit)}</td>
              <td>{formatStones(row.deposit * BASIN_STONE_MULTIPLIER)}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <p className={styles.stoneNote}>* 内容表只配到化神 500，炼虚及以上按最高档兜底。</p>
    </section>

    <details className={styles.advanced}>
      <summary>计算口径</summary>
      <div className={styles.methodBody}>
        <div className={styles.formula} dangerouslySetInnerHTML={{ __html: FORMULA }} />
        <p className={styles.symbols}>
          V<sub>T</sub> 目标品基价，p 实际售价比例，c<sub>s</sub> 起步品单件成本（自炼材料或购入价），
          n 起步件数 2<sup>T-s</sup>，d<sub>s</sub> 单件炼制天数，B 盆子格数，D 每月生产日。
          分母第一项 n d<sub>s</sub>/D 是炼器月数，第二项 (n−1)/B 是聚宝月数。
          比灵石 = 月均净收益 − 灵石基准 × 聚宝月数 ÷ 周期。
        </p>
        <p className={styles.note}>
          储物容器无品质/词条，每品三种同价，合出哪种都不影响期望；售价按难度比例线性折算，不模拟商店波动。
          月均净收益是整批货摊到各月的平均值，不是每月现金流；首轮凑对通常多耗 20–40%。
        </p>
      </div>
    </details>

    <details className={styles.advanced}>
      <summary>高级参数</summary>
      <div className={styles.advancedRow}>
        <NumberField
          label="每炉件数"
          value={config.pieces}
          min={6}
          max={12}
          suffix="件"
          onChange={value => update({ pieces: Math.round(value) })}
        />
        <NumberField
          label="盆子格数"
          value={config.basinCount}
          min={1}
          max={11}
          suffix="格"
          onChange={value => update({ basinCount: Math.round(value) })}
        />
        <NumberField
          label="生产日/月"
          value={config.prodDaysPerMonth}
          min={10}
          max={30}
          suffix="天"
          onChange={value => update({ prodDaysPerMonth: Math.round(value) })}
        />
        {config.source === 'buy' && <div className={styles.control}>
          <span>购入系数</span>
          <input
            className={styles.slider}
            type="range"
            min={0.5}
            max={1.5}
            step={0.05}
            value={config.buyFactor}
            aria-label="购入系数"
            onChange={event => update({ buyFactor: Number(event.target.value) })}
          />
          <span className={styles.sliderValue}>{config.buyFactor.toFixed(2)}×</span>
        </div>}
      </div>
      <div className={styles.tableWrap}>
        <table className={styles.paramTable} aria-label="品级参数">
          <thead>
            <tr>
              <th scope="col">品级</th>
              <th scope="col">基价</th>
              <th scope="col">炼制天数</th>
              <th scope="col">主料单价</th>
              <th scope="col">辅料单价</th>
            </tr>
          </thead>
          <tbody>
            {config.tiers.map((tier, index) => <tr key={TIER_LABELS[index]}>
              <th scope="row">
                <i className={styles.tierDot} style={{ background: TIER_COLORS[index] }} />
                {TIER_LABELS[index]}
              </th>
              <td><TableNumber label={`${TIER_LABELS[index]}基价`} value={tier.value} onChange={value => setTier(index, { value })} /></td>
              <td><TableNumber label={`${TIER_LABELS[index]}炼制天数`} value={tier.craftDays} onChange={value => setTier(index, { craftDays: value })} /></td>
              <td><TableNumber label={`${TIER_LABELS[index]}主料单价`} value={tier.mainPrice} onChange={value => setTier(index, { mainPrice: value })} /></td>
              <td><TableNumber label={`${TIER_LABELS[index]}辅料单价`} value={tier.fillerPrice} onChange={value => setTier(index, { fillerPrice: value })} /></td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <p className={styles.advancedNote}>
        每炉件数只影响材料成本，不改变单件炼制天数；基价同时用于购买成本和目标售价。
      </p>
    </details>
  </main>
}
