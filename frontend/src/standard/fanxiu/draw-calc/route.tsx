import React, { useState } from 'react'
import { calculateDraws, defaultDrawSettings, DRAW_STORAGE_KEY, loadDrawSettings, parseInitialDraws } from './drawCalculator'
import type { DrawRule, DrawSettings } from './drawCalculator'
import './drawCalculator.css'

const ruleFields = [
  ['maxDraws', '截止抽数'],
  ['step', '每满(抽)'],
  ['reward', '赠送(抽)'],
] as const

function runCalculation(settings: DrawSettings) {
  return calculateDraws(parseInitialDraws(settings.initialDrawsStr), settings.rules)
}

export default function DrawCalculatorRoute() {
  const [settings, setSettings] = useState(() => loadDrawSettings(window.localStorage))
  const [result, setResult] = useState(() => runCalculation(settings))
  const [status, setStatus] = useState('计算完成')

  function updateSettings(next: DrawSettings) {
    setSettings(next)
    try {
      window.localStorage.setItem(DRAW_STORAGE_KEY, JSON.stringify(next))
    } catch {
      setStatus('无法保存本地设置')
    }
  }

  function updateRule(index: number, field: keyof DrawRule, value: number | undefined) {
    updateSettings({ ...settings, rules: settings.rules.map((rule, i) => i === index ? { ...rule, [field]: value } : rule) })
  }

  function addRule() {
    const lastRule = settings.rules[settings.rules.length - 1]
    const maxDraws = lastRule?.maxDraws === undefined ? 200 : lastRule.maxDraws + 400
    updateSettings({ ...settings, rules: [...settings.rules, { maxDraws, step: 20, reward: 1 }] })
  }

  function reset() {
    const defaults = defaultDrawSettings()
    setStatus('已恢复默认规则')
    updateSettings(defaults)
    setResult(runCalculation(defaults))
  }

  return <div className="fanxiu-draw-calculator">
    <header className="draw-header">
      <h2>凡修活动抽数计算</h2>
      <button type="button" onClick={reset}>恢复默认规则</button>
    </header>
    <div className="draw-layout">
      <form className="draw-column" onSubmit={event => {
        event.preventDefault()
        setResult(runCalculation(settings))
        setStatus('计算完成')
      }}>
        <section className="draw-card">
          <h3>基础设置</h3>
          <label htmlFor="fanxiu-initial-draws">当前拥有抽数 (直接抽)</label>
          <div className="draw-expression">
            <input id="fanxiu-initial-draws" value={settings.initialDrawsStr}
              onChange={event => updateSettings({ ...settings, initialDrawsStr: event.target.value })}
              placeholder="支持输入算式，如 192+30*2" />
            <output htmlFor="fanxiu-initial-draws">= {parseInitialDraws(settings.initialDrawsStr)}</output>
          </div>
        </section>
        <section className="draw-card">
          <header className="draw-rules-header">
            <h3>赠送规则配置</h3>
            <button type="button" onClick={addRule}>添加规则</button>
          </header>
          <div className="draw-rules">
            {settings.rules.map((rule, index) => <fieldset className="draw-rule" key={index}>
              <legend>规则 #{index + 1}</legend>
              <div className="draw-rule-fields">
                {ruleFields.map(([field, label]) => <label key={field}>
                  {label}
                  <input type="number" step="any" value={rule[field] ?? ''} onChange={({ target }) =>
                    updateRule(index, field, Number.isNaN(target.valueAsNumber) ? undefined : target.valueAsNumber)} />
                </label>)}
                {settings.rules.length > 1 && <button type="button" aria-label={`删除规则 ${index + 1}`} onClick={() =>
                  updateSettings({ ...settings, rules: settings.rules.filter((_, i) => i !== index) })}>删除</button>}
              </div>
            </fieldset>)}
          </div>
        </section>
        <button type="submit" className="draw-submit">开始计算</button>
      </form>
      <div className="draw-column">
        <dl className="draw-card draw-summary">
          <div><dt>最终累计抽数</dt><dd>{result.totalDraws}</dd></div>
          <div><dt>白嫖赠送抽数</dt><dd>{String(result.totalFree)}</dd></div>
        </dl>
        <p className="draw-status" role="status">{result.reachedLimit
          ? '计算次数过多，可能触发了无限循环规则，已强制停止'
          : status}</p>
        {result.logs.length > 0 && <section className="draw-card">
          <h3>计算推演过程</h3>
          <ul className="draw-log">
            {result.logs.map(log => <li key={log.step}>
              <span>[{log.step}抽]</span><span>{log.msg}</span><span>剩余库存: {String(log.stock)}</span>
            </li>)}
          </ul>
        </section>}
      </div>
    </div>
  </div>
}
