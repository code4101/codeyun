import React, { useEffect, useState, type InputHTMLAttributes } from 'react'
import {
  anchoredCuts, calculateLottery, fitCutCount, formatNumber, formatPercent, loadLotterySettings,
  lotteryPresets, LOTTERY_STORAGE_KEY, MAX_GUARANTEE_COUNT, MIN_GUARANTEE_COUNT,
  normalizeGuaranteeCount, normalizeTargetHitCount, presetCuts, roundProbability,
} from './lotteryModel'
import './lotteryModel.css'

type NumericFieldProps = Omit<InputHTMLAttributes<HTMLInputElement>, 'value'> & {
  value: number
  onCommit: (value: number | undefined) => void
}

function NumericField({ value, onCommit, ...props }: NumericFieldProps) {
  const [draft, setDraft] = useState<string | null>(null)
  return <input {...props} type="number" value={draft ?? value}
    onChange={event => setDraft(event.target.value)}
    onBlur={event => {
      if (draft === null) return
      const next = event.currentTarget.valueAsNumber
      setDraft(null)
      if (next !== value) onCommit(Number.isNaN(next) ? undefined : next)
    }}
    onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
}

export default function LotteryModelRoute() {
  const [settings, setSettings] = useState(() => loadLotterySettings(window.localStorage))
  const [status, setStatus] = useState('')
  const { guaranteeCount, targetHitCount, cutPositions } = settings
  const { cuts, rows, expectedDraws, expectedSavedDraws, hitRatePerDraw, expectedTotalDraws } = calculateLottery(settings)

  useEffect(() => {
    try {
      window.localStorage.setItem(LOTTERY_STORAGE_KEY, JSON.stringify(settings))
    } catch {
      setStatus('无法保存本地设置')
    }
  }, [settings])

  function applyPreset(preset: typeof lotteryPresets[number]) {
    setSettings(previous => ({ ...previous, cutPositions: presetCuts(preset.key, previous.guaranteeCount) }))
    setStatus(`已套用${preset.label}模型`)
  }

  function changeGuarantee(value: number | undefined) {
    const next = normalizeGuaranteeCount(value)
    setSettings({ ...settings, guaranteeCount: next, cutPositions: fitCutCount(next, cutPositions) })
    setStatus('')
  }

  const metrics = [
    ['单次中奖期望', `${formatNumber(expectedDraws, 3)} 抽`],
    ['平均每抽中奖份额', formatPercent(hitRatePerDraw)],
    ['相对纯保底节省', `${formatNumber(expectedSavedDraws, 3)} 抽`],
    ['目标期望抽数', `${formatNumber(expectedTotalDraws, 3)} 抽`],
  ]

  return <div className="fanxiu-lottery-model">
    <header className="lottery-header">
      <h2>抽奖期望模型</h2>
      <button type="button" onClick={() => applyPreset(lotteryPresets[0])}>恢复默认</button>
    </header>
    <div className="lottery-workspace">
      <section className="lottery-card">
        <h3>切片模型</h3>
        <details className="lottery-help">
          <summary>模型说明</summary>
          <p>表格填写的是 P(T≤k) 的累计位置，最后一抽固定为 100%。计算时自动排序。</p>
          <p>修改任意中间抽次后，模型会以该抽次为锚点，按软保底曲线重排前后区间。</p>
          <p>例如第 5 抽设为 10%，前 4 抽会自动落在 0% 到 10% 之间。</p>
        </details>
        <div className="lottery-settings">
          <label>保底次数
            <NumericField value={guaranteeCount} min={MIN_GUARANTEE_COUNT} max={MAX_GUARANTEE_COUNT} step={1}
              onCommit={changeGuarantee} />
          </label>
          <label>目标中奖次数
            <NumericField value={targetHitCount} min={0} step="any" onCommit={value => {
              setSettings({ ...settings, targetHitCount: normalizeTargetHitCount(value) })
              setStatus('')
            }} />
          </label>
        </div>
        <div className="lottery-presets" aria-label="模型预设" role="group">
          {lotteryPresets.map(preset => <button type="button" key={preset.key} onClick={() => applyPreset(preset)}>
            {preset.label}
          </button>)}
        </div>
        <div className="lottery-table-scroll">
          <table aria-label="累计切片位置">
            <thead><tr><th scope="col">抽次</th><th scope="col">切片位置(%)</th></tr></thead>
            <tbody>{rows.map(row => <tr key={row.draw}>
              <th scope="row">第{row.draw}抽</th>
              <td>{row.draw < guaranteeCount ? <NumericField aria-label={`第${row.draw}抽切片位置 (%)`}
                value={Number((roundProbability(row.cumulative) * 100).toFixed(2))} min={0} max={100} step={0.01}
                onCommit={value => {
                  setSettings({ ...settings, cutPositions: anchoredCuts(guaranteeCount, row.draw, value) })
                  setStatus('')
                }} /> : '100.00'}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <div className="lottery-track">
          {cuts.map((value, index) => <span key={index} className="lottery-marker"
            style={{ left: `${value * 100}%` }} title={`切片位置 ${formatPercent(value)}`} />)}
          <div className="lottery-axis"><span>0%</span><span>100%</span></div>
        </div>
        <p className="lottery-formula">E[T] = {guaranteeCount} - Σ累计切片 = {formatNumber(expectedDraws, 3)} 抽</p>
        <div className="lottery-status" role="status">{status}</div>
      </section>
      <div className="lottery-results">
        <section className="lottery-card">
          <h3>结果</h3>
          <dl className="lottery-metrics">{metrics.map(([label, value]) => <div key={label}>
            <dt>{label}</dt><dd>{value}</dd>
          </div>)}</dl>
          <div className="lottery-strip" role="img" aria-label="正好中奖概率分布">
            {rows.map(({ draw, exact }, index) => exact > 0 && <span key={draw}
              style={{ width: `${Math.max(exact * 100, 0.8)}%`, backgroundColor: `hsl(${204 + (index * 23) % 120} 72% 58%)` }}
              title={`第${draw}抽：${formatPercent(exact)}`} />)}
          </div>
        </section>
        <section className="lottery-card">
          <h3>分布表</h3>
          <div className="lottery-table-scroll">
            <table aria-label="中奖概率分布">
              <thead><tr>{['抽次', '累计中奖', '正好中奖', '线段'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
              <tbody>{rows.map(row => <tr key={row.draw}>
                <th scope="row">第{row.draw}抽</th>
                <td>{formatPercent(row.cumulative)}</td>
                <td className="lottery-exact">{formatPercent(row.exact)}</td>
                <td>{formatPercent(row.rangeStart)} - {formatPercent(row.cumulative)}</td>
              </tr>)}</tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  </div>
}
