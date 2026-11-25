import React, { useEffect, useMemo, useRef, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import {
  calculateQiji, CRIT_POINT_COST, DEFAULT_SETTINGS, formatMultiplier, formatNumber, formatPercent,
  loadQijiSettings, STORAGE_KEY, type QijiSettings,
} from './qijiOptimizer'
import styles from './qijiZhumo.module.css'

interface NumberFieldProps {
  id: string
  label: string
  value: number | null
  min?: number
  max?: number
  step?: number
  precision?: number
  onChange: (value: number | null) => void
}

function NumberField({ id, label, value, min = 0, max, step = 1, precision, onChange }: NumberFieldProps) {
  const [draft, setDraft] = useState<string | null>(null)
  const bounded = (number: number) => {
    const rounded = precision === undefined ? number : Number(number.toFixed(precision))
    return Math.min(max ?? Infinity, Math.max(min, rounded))
  }
  const decrementDisabled = value !== null && value <= min
  const incrementDisabled = value !== null && max !== undefined && value >= max

  function move(direction: 1 | -1) {
    if (direction === 1 ? incrementDisabled : decrementDisabled) return
    const current = Number(draft ?? value) || 0
    setDraft(null)
    onChange(bounded(current + direction * step))
  }

  return <div className={styles.numberField}>
    <input id={id} type="number" min={min} max={max} step={step} value={draft ?? value ?? ''}
      onChange={event => {
        setDraft(event.currentTarget.value)
        const number = event.currentTarget.valueAsNumber
        onChange(Number.isFinite(number) ? bounded(number) : null)
      }}
      onBlur={() => setDraft(null)}
      onKeyDown={event => {
        if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
          event.preventDefault()
          move(event.key === 'ArrowUp' ? 1 : -1)
        } else if (event.key === 'Enter') {
          event.currentTarget.blur()
        }
      }} />
    <div className={styles.steppers}>
      <button type="button" aria-label={`增加${label}`} disabled={incrementDisabled} onClick={() => move(1)}>▴</button>
      <button type="button" aria-label={`减少${label}`} disabled={decrementDisabled} onClick={() => move(-1)}>▾</button>
    </div>
  </div>
}

function CalculationHelp() {
  const help = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    function closeOutside(event: PointerEvent) {
      const details = help.current
      if (details?.open && event.target instanceof Node && !details.contains(event.target)) details.open = false
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [])

  return <details ref={help} className={styles.help} onKeyDown={event => {
    if (event.key !== 'Escape' || !event.currentTarget.open) return
    event.currentTarget.open = false
    event.currentTarget.querySelector('summary')?.focus()
  }}>
    <summary aria-label="查看计算说明">?</summary>
    <div className={styles.helpContent}>
      <p>DPS = 最终攻击力 x 攻速倍率。</p>
      <p>降神令每 5 个折算 1 次可升级次数，计算时只使用可完整升级的次数。</p>
      <p>暴击按固定 10 点预留；当前不纳入仙力，剩余点数只在攻击和攻速之间搜索。</p>
      <p>攻击点数按增量列表逐级累加；列表用完后，每级使用“列表后增量”。</p>
      <p>攻速线性模式为 1 + n x r，复利模式为 (1 + r)^n。</p>
    </div>
  </details>
}

type SetSetting = <Key extends keyof QijiSettings>(key: Key, value: QijiSettings[Key]) => void
type QijiResult = ReturnType<typeof calculateQiji>

function Resources({ settings, result, set }: { settings: QijiSettings; result: QijiResult; set: SetSetting }) {
  const { totalPoints, tokensLeft, pointsLeft } = result
  return <section className={styles.panel} aria-labelledby="qiji-resources">
    <header className={styles.panelHeader}><h2 id="qiji-resources">资源</h2><CalculationHelp /></header>
    <div className={styles.resources}>
      <div className={styles.setting}>
        <div className={styles.labelLine}>
          <label htmlFor="qiji-tokens">降神令数量</label>
          <span>可升级 {totalPoints} 次{tokensLeft ? `，余 ${tokensLeft}` : ''}</span>
        </div>
        <NumberField id="qiji-tokens" label="降神令数量" value={settings.jiangshenTokenCount} max={100000} step={5}
          onChange={value => set('jiangshenTokenCount', value)} />
        <small>暴击固定 {CRIT_POINT_COST} 点，攻击/攻速可分配 {pointsLeft} 点{tokensLeft ? `；降神令余 ${tokensLeft}` : ''}</small>
      </div>
      <div className={styles.setting}>
        <label htmlFor="qiji-top">显示前 N 名</label>
        <NumberField id="qiji-top" label="显示前 N 名" value={settings.topCount} min={1} max={100} precision={0}
          onChange={value => set('topCount', value)} />
      </div>
    </div>
  </section>
}

function AttackConfig({ settings, result, set }: { settings: QijiSettings; result: QijiResult; set: SetSetting }) {
  return <div className={styles.configStack}>
    <div className={styles.inlineSetting}>
      <label htmlFor="qiji-base">基础攻击</label>
      <NumberField id="qiji-base" label="基础攻击" value={settings.baseAttack} onChange={value => set('baseAttack', value)} />
    </div>
    <div className={styles.setting}>
      <div className={styles.labelLine}>
        <label htmlFor="qiji-increments">每级增幅</label>
        <span id="qiji-increment-status" className={result.error ? styles.errorText : undefined}>
          {result.error || `已解析 ${result.incrementCount} 级`}
        </span>
      </div>
      <textarea id="qiji-increments" rows={3} spellCheck={false} value={settings.incrementText}
        aria-invalid={Boolean(result.error)} aria-describedby="qiji-increment-status"
        onChange={event => set('incrementText', event.currentTarget.value)} />
    </div>
    <div className={styles.inlineSetting}>
      <label htmlFor="qiji-cap">列表后增量</label>
      <NumberField id="qiji-cap" label="列表后增量" value={settings.capIncrement} precision={2}
        onChange={value => set('capIncrement', value)} />
    </div>
  </div>
}

function SpeedConfig({ settings, set }: { settings: QijiSettings; set: SetSetting }) {
  return <div className={styles.configStack}>
    <div className={styles.inlineSetting}>
      <label htmlFor="qiji-speed">每级攻速(%)</label>
      <NumberField id="qiji-speed" label="每级攻速(%)" value={settings.speedPercent} precision={2}
        onChange={value => set('speedPercent', value)} />
    </div>
    <div className={styles.inlineSetting}>
      <span id="qiji-speed-mode">攻速模型</span>
      <div className={styles.mode} role="radiogroup" aria-labelledby="qiji-speed-mode">
        <label><input type="radio" name="qiji-speed" value="linear" checked={settings.speedMode === 'linear'}
          onChange={() => set('speedMode', 'linear')} /><span>线性</span></label>
        <label><input type="radio" name="qiji-speed" value="compound" checked={settings.speedMode === 'compound'}
          onChange={() => set('speedMode', 'compound')} /><span>复利</span></label>
      </div>
    </div>
  </div>
}

function BestAllocation({ settings, result, set }: { settings: QijiSettings; result: QijiResult; set: SetSetting }) {
  const { best, critPoints, error } = result
  return <section className={styles.panel} aria-labelledby="qiji-best">
    <header className={styles.panelHeader}>
      <h2 id="qiji-best">最优分配</h2><span>暴击占用 {critPoints} 点</span>
    </header>
    <div className={styles.panelBody}>
      {error && <p className={styles.alert} role="alert">{error}</p>}
      {best && <div className={styles.metric}>
        <span>有效 DPS</span><strong>{formatNumber(best.dps, 3)}</strong>
      </div>}
      <CatalogViewport label="属性配置" className={styles.tableScroll}>
        <table className={styles.statTable} aria-label="属性配置与等级分配点数">
          <colgroup><col /><col /><col /><col /></colgroup>
          <thead><tr>
            <th scope="col">属性</th><th scope="col">等级分配点数</th><th scope="col">当前效果</th><th scope="col">基础与配置</th>
          </tr></thead>
          <tbody>
            <tr>
              <th scope="row">攻击</th><td><strong>{best?.attackLevels ?? 0}</strong></td>
              <td>{best ? `最终 ${formatNumber(best.attackValue)}` : '-'}</td>
              <td><AttackConfig settings={settings} result={result} set={set} /></td>
            </tr>
            <tr><th scope="row">仙力</th><td><strong>0</strong></td><td>未启用</td><td><small>当前不走仙力体系</small></td></tr>
            <tr>
              <th scope="row">攻速</th><td><strong>{best?.speedLevels ?? 0}</strong></td>
              <td>{best ? formatMultiplier(best.speedMultiplier) : '-'}</td>
              <td><SpeedConfig settings={settings} set={set} /></td>
            </tr>
            <tr><th scope="row">暴击</th><td><strong>{critPoints}</strong></td><td>已预留</td><td><small>固定消耗 {CRIT_POINT_COST} 点</small></td></tr>
          </tbody>
        </table>
      </CatalogViewport>
    </div>
  </section>
}

function CandidateAllocations({ result }: { result: QijiResult }) {
  return <section className={styles.panel} aria-labelledby="qiji-candidates">
    <header className={styles.panelHeader}>
      <h2 id="qiji-candidates">候选分配</h2><span>剩余 {result.pointsLeft} 点</span>
    </header>
    <div className={styles.panelBody}>
      <CatalogViewport label="候选分配表" className={styles.tableScroll}>
        <table className={styles.candidates} aria-labelledby="qiji-candidates">
          <thead><tr>
            <th scope="col">#</th><th scope="col">攻击点</th><th scope="col">攻速点</th>
            <th scope="col">最终攻击</th><th scope="col">攻速倍率</th><th scope="col">DPS</th><th scope="col">相对最优</th>
          </tr></thead>
          <tbody>{result.top.map((row, index) => <tr key={row.attackLevels}>
            <th scope="row">{index + 1}</th><td>{row.attackLevels}</td><td>{row.speedLevels}</td>
            <td>{formatNumber(row.attackValue)}</td><td>{formatMultiplier(row.speedMultiplier)}</td>
            <td>{formatNumber(row.dps, 3)}</td>
            <td><div className={styles.relative}>
              <div className={styles.bar} aria-hidden="true"><span style={{ width: formatPercent(row.relativeDps, 4) }} /></div>
              {formatPercent(row.relativeDps)}
            </div></td>
          </tr>)}
          {!result.top.length && <tr><td colSpan={7} className={styles.empty}>暂无数据</td></tr>}</tbody>
        </table>
      </CatalogViewport>
    </div>
  </section>
}

export default function QijiZhumoRoute() {
  const [settings, setSettings] = useState<QijiSettings>(loadQijiSettings)
  const [status, setStatus] = useState('')
  const result = useMemo(() => calculateQiji(settings), [settings])

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(settings))
    } catch {
      // Calculations remain available with local storage disabled.
    }
  }, [settings])

  const set: SetSetting = (key, value) => {
    setSettings(previous => ({ ...previous, [key]: value }))
    setStatus('')
  }

  function reset() {
    setSettings(DEFAULT_SETTINGS)
    setStatus('已恢复默认参数')
  }

  return <div className={styles.page}>
    <header className={styles.pageHeader}>
      <div>
        <h1>活动列表 · 奇技诛魔</h1>
        <p>扣除暴击后的攻击/攻速 DPS 计算；普通关卡用环绕类速度快，无尽模式用弹幕类生存久。</p>
      </div>
      <div className={styles.reset}>
        <button type="button" onClick={reset}>恢复默认</button>
        <span role="status">{status}</span>
      </div>
    </header>
    <Resources settings={settings} result={result} set={set} />
    <BestAllocation settings={settings} result={result} set={set} />
    <CandidateAllocations result={result} />
  </div>
}
