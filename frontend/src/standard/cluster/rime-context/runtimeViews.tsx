import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  fetchRimePerformanceStats, fetchRimeRuntimeConfig, resetRimePerformanceStats, updateRimeRuntimeConfig,
  type RimePerformanceResponse, type RimeRuntimeConfigField, type RimeRuntimeConfigResponse, type RimeRuntimeConfigValue,
} from '@/api/rimeContextPrediction'
import type { AccountSession } from '@/features/account/accountSession'
import { formatDateTime, formatNumber } from './rimeFormat'
import { configGroups, configHint, displayPerformanceSection, formatMs, formatPerfRatio, getPerfBarWidth,
  performanceOverview, runtimeOptions } from './runtimeViewModel'

type PanelProps = { account: AccountSession; entryId: string }
type Feedback = { error?: boolean; text: string }

export function useRimeOperation(account: AccountSession, entryId: string) {
  const [operation, setOperation] = useState('')
  const scope = useRef<{ signal: AbortSignal; busy: boolean } | null>(null)
  useLayoutEffect(() => {
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    scope.current = { signal: lifetime.signal, busy: false }
    const unsubscribe = account.subscribe(() => { if (generation !== account.getGeneration()) lifetime.abort() })
    return () => { lifetime.abort(); unsubscribe(); scope.current = null }
  }, [account, entryId])

  const run = useCallback(async function run<T>(kind: string, request: (signal: AbortSignal) => Promise<T>,
    done: (value: T) => void, failed: (error: unknown) => void) {
    const active = scope.current
    if (!active || active.busy || active.signal.aborted) return
    active.busy = true
    setOperation(kind)
    try {
      const value = await request(active.signal)
      if (!active.signal.aborted) done(value)
    } catch (error) {
      if (!active.signal.aborted) failed(error)
    } finally {
      active.busy = false
      if (!active.signal.aborted) setOperation('')
    }
  }, [])
  return { operation, run }
}

function RuntimeHeading({ title, directory, children }: {
  title: string; directory?: string | null; children: React.ReactNode
}) {
  return <header className="rime-native-heading">
    <div><strong>{title}</strong>{directory && <span className="rime-native-path" title={directory}>目录 {directory}</span>}</div>
    <div className="rime-native-actions">{children}</div>
  </header>
}

function Message({ feedback }: { feedback: Feedback | null }) {
  return feedback && <p className="rime-native-message" role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>
}

function RuntimeInput({ id, name, field, value, disabled, onChange }: {
  id: string; name: string; field: RimeRuntimeConfigField; value: RimeRuntimeConfigValue | undefined;
  disabled: boolean; onChange: (value: RimeRuntimeConfigValue) => void;
}) {
  if (field.type === 'bool') return <input id={id} type="checkbox" role="switch" checked={Boolean(value)}
    disabled={disabled} onChange={event => onChange(event.currentTarget.checked)} />
  if (field.type === 'enum') return <select id={id} disabled={disabled} value={String(value ?? '')}
    onChange={event => onChange(event.currentTarget.value)}>
    {runtimeOptions(name, field).map(option => <option key={option.value} value={option.value} title={option.detail}>{option.label}</option>)}
  </select>
  return <input id={id} type="number" min={field.min} max={field.max} step={field.type === 'float' ? 'any' : 1}
    disabled={disabled} value={typeof value === 'number' ? value : ''}
    onChange={event => onChange(Number.isFinite(event.currentTarget.valueAsNumber) ? event.currentTarget.valueAsNumber : null)} />
}

export function RuntimeConfigView({ account, entryId }: PanelProps) {
  const [config, setConfig] = useState<RimeRuntimeConfigResponse | null>(null)
  const [draft, setDraft] = useState<Record<string, RimeRuntimeConfigValue>>({})
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const { operation, run } = useRimeOperation(account, entryId)
  const changed = Boolean(config && Object.keys(draft).some(key => draft[key] !== config.config[key]))
  const reset = () => setDraft({ ...config?.config })

  function display(value: RimeRuntimeConfigResponse) {
    setConfig(value)
    setDraft({ ...value.config })
  }

  useEffect(() => {
    void run('load', signal => fetchRimeRuntimeConfig(entryId, signal), display,
      error => setFeedback({ error: true, text: errorMessage(error) }))
  }, [entryId, run])

  function save() {
    if (!changed || !config?.available) return
    setFeedback(null)
    void run('save', signal => updateRimeRuntimeConfig(entryId, { config: draft }, signal), value => {
      display(value)
      const deployFailed = value.deploy?.ok === false
      setFeedback({ error: deployFailed || !value.available, text: value.message || (deployFailed
        ? '运行配置已保存，但自动重新部署失败' : '运行配置已保存并已重新部署') })
    }, error => setFeedback({ error: true, text: errorMessage(error) }))
  }

  return <form className="rime-native-body" aria-busy={Boolean(operation)} onSubmit={event => { event.preventDefault(); save() }}>
    <RuntimeHeading title="运行配置" directory={config?.rime_dir}>
      <button type="button" disabled={!changed || Boolean(operation)} onClick={reset}>恢复</button>
      <button type="submit" className="rime-native-primary" disabled={!changed || !config?.available || Boolean(operation)}>
        {operation === 'save' ? '正在保存…' : '保存配置'}
      </button>
    </RuntimeHeading>
    {operation === 'load' && <p role="status" className="rime-native-message">正在读取运行配置…</p>}
    <Message feedback={feedback} />
    {config && !config.available && <p className="rime-native-message">{config.message}</p>}
    {config?.available && <>
      {config.missing_keys.length > 0 && <p className="rime-native-message">rime.lua 缺少 {config.missing_keys.length} 个可视化配置项。</p>}
      <div className="rime-native-table-scroll"><table className="rime-native-table rime-native-config" aria-label="小狼毫运行配置">
        {configGroups(config).map(group => <tbody key={group.title}>
          <tr><th colSpan={3} scope="rowgroup">{group.title}</th></tr>
          {group.keys.map(key => <tr key={key}>
            <td><label htmlFor={`rime-config-${key}`}>{config.fields[key].label || key}</label></td>
            <td><RuntimeInput id={`rime-config-${key}`} name={key} field={config.fields[key]} value={draft[key]}
              disabled={Boolean(operation)} onChange={value => setDraft(previous => ({ ...previous, [key]: value }))} /></td>
            <td className="rime-native-config-hint">{configHint(key, draft[key])}</td>
          </tr>)}
        </tbody>)}
      </table></div>
    </>}
  </form>
}

export function PerformanceView({ account, entryId }: PanelProps) {
  const [data, setData] = useState<RimePerformanceResponse | null>(null)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const { operation, run } = useRimeOperation(account, entryId)
  const enabled = Boolean(data?.config.enable_perf_debug)
  const totals = performanceOverview(data)

  const refresh = useCallback((kind = 'load') => {
    void run(kind, signal => fetchRimePerformanceStats(entryId, signal), value => {
      setData(value)
      if (kind === 'load') setFeedback(null)
    }, error => {
      setData(null)
      setFeedback({ error: true, text: errorMessage(error) })
    })
  }, [entryId, run])

  useEffect(() => refresh(), [refresh])
  useEffect(() => {
    if (!enabled) return
    const timer = window.setInterval(() => refresh('poll'), 2500)
    return () => window.clearInterval(timer)
  }, [enabled, refresh])

  function toggle(value: boolean) {
    setFeedback(null)
    void run('toggle', async signal => {
      const configuration = await updateRimeRuntimeConfig(entryId, { config: { enable_perf_debug: value } }, signal)
      const performance = await fetchRimePerformanceStats(entryId, signal)
      return { configuration, performance }
    }, ({ configuration, performance }) => {
      setData(performance)
      const deployFailed = configuration.deploy?.ok === false
      setFeedback({ error: deployFailed || !configuration.available, text: configuration.message || (deployFailed
        ? '运行配置已保存，但自动重新部署失败' : `性能调试已${value ? '开启' : '关闭'}并重新部署`) })
    }, error => setFeedback({ error: true, text: errorMessage(error) }))
  }

  function reset() {
    setFeedback(null)
    void run('reset', signal => resetRimePerformanceStats(entryId, signal), value => {
      setData(value)
      setFeedback({ text: value.message || '性能统计已清零' })
    }, error => setFeedback({ error: true, text: errorMessage(error) }))
  }

  return <section className="rime-native-body" aria-busy={Boolean(operation && operation !== 'poll')}>
    <RuntimeHeading title="性能调试" directory={data?.rime_dir}>
      <label className="rime-native-toggle">调试 <input type="checkbox" role="switch" checked={enabled}
        disabled={!data || Boolean(operation)} onChange={event => toggle(event.currentTarget.checked)} /></label>
      <button type="button" disabled={!data?.available || Boolean(operation)} onClick={reset}>
        {operation === 'reset' ? '正在清零…' : '清零'}
      </button>
      <button type="button" disabled={Boolean(operation)} onClick={() => refresh()}>刷新</button>
    </RuntimeHeading>
    {operation === 'load' && <p role="status" className="rime-native-message">正在读取性能统计…</p>}
    <Message feedback={feedback} />
    {data && <section className="rime-native-summary" aria-label="性能概览">
      <span><strong>初始化</strong>{formatMs(totals.initTotalMs)}</span>
      <span><strong>输入</strong>{formatMs(totals.inputTotalMs)}</span>
      <span><strong>输入次数</strong>{formatNumber(totals.inputCount)}</span>
      <span><strong>保存</strong>{formatMs(totals.saveTotalMs)}</span>
      <span><strong>统计项</strong>{formatNumber(totals.sectionCount)}</span>
      {data.updated_at && <span><strong>更新</strong>{formatDateTime(data.updated_at)}</span>}
    </section>}
    {data && (!data.available || data.status === 'empty') && <p className="rime-native-message">{data.message}</p>}
    {data?.available && data.status !== 'empty' && <PerformanceTables data={data} totals={totals} />}
  </section>
}

function PerformanceTables({ data, totals }: { data: RimePerformanceResponse; totals: ReturnType<typeof performanceOverview> }) {
  const recent = data.recent_queries.slice(-40)
  return <>
    {totals.groups.map(group => <section key={group.key} className="rime-native-metric-group">
      <header><strong>{group.title}</strong><span>{group.detail}</span></header>
      <div className="rime-native-table-scroll"><table className="rime-native-table" aria-label={`小狼毫${group.title}性能统计`}>
        <thead><tr>{['环节', '次数', '耗时', '平均', '最大', '最近'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{group.sections.map(section => <tr key={section.key}>
          <td title={section.key}>{displayPerformanceSection(section.key)}</td>
          <td>{formatNumber(section.count)}</td>
          <td><div className="rime-native-meter" title={`累计 ${formatMs(section.total_ms)}，相对本阶段最慢环节 ${formatPerfRatio(section.total_ms, group.maxTotalMs)}`}>
            <span aria-hidden="true" style={{ width: getPerfBarWidth(section.total_ms, group.maxTotalMs) }} />
            <strong>{formatMs(section.total_ms)}</strong> <small>{formatPerfRatio(section.total_ms, group.maxTotalMs)}</small>
          </div></td>
          <td>{formatMs(section.avg_ms)}</td><td>{formatMs(section.max_ms)}</td><td>{formatMs(section.last_ms)}</td>
        </tr>)}</tbody>
      </table></div>
    </section>)}
    {recent.length > 0 && <section className="rime-native-metric-group">
      <header><strong>最近输入轨迹</strong><span>记录 Rime 调用到 Lua 预测器时看到的输入段。</span></header>
      <div className="rime-native-table-scroll"><table className="rime-native-table rime-native-traces" aria-label="小狼毫最近输入轨迹">
        <thead><tr>{['序号', '完整输入', '输入段', '段位', '间隔', '耗时', '候选', '输出', '结果'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{recent.map(query => <tr key={query.seq}>
          <td>{query.seq}</td><td title={query.full_input}>{query.full_input || '-'}</td><td title={query.input}>{query.input || '-'}</td>
          <td>{query.seg_start}-{query.seg_end}</td><td>{formatMs(query.gap_ms)}</td><td>{formatMs(query.duration_ms)}</td>
          <td>{formatNumber(query.candidate_count)}</td><td>{formatNumber(query.yielded_count)}</td><td>{query.reason || '-'}</td>
        </tr>)}</tbody>
      </table></div>
    </section>}
    {Object.keys(data.runtime).length > 0 && <div className="rime-native-table-scroll">
      <table className="rime-native-table" aria-label="小狼毫运行快照"><tbody>
        {Object.entries(data.runtime).map(([key, value]) => <tr key={key}>
          <th scope="row">{key}</th><td>{typeof value === 'number' ? formatNumber(value) : String(value ?? '')}</td>
        </tr>)}
      </tbody></table>
    </div>}
  </>
}
