import React, { useEffect, useRef, useState } from 'react'
import type { NodeConfig } from '@lingnet/deviceApi'
import type { SidebarPreferences, SidebarSettingOptions } from '@lingnet/sessionDocumentPanels'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import './lingnetSidebarSettings.css'

type RetrySettings = Pick<NodeConfig, 'chat_retry_max' | 'chat_retry_delay_seconds'>
const retrySettings = (config: NodeConfig): RetrySettings => ({
  chat_retry_max: config.chat_retry_max,
  chat_retry_delay_seconds: config.chat_retry_delay_seconds ?? 60,
})

function Setting({ label, help, children }: { label: string; help: string; children: React.ReactNode }) {
  return <section aria-label={label} className="lingnet-setting-row">
    <div className="lingnet-setting-caption"><strong>{label}</strong><details>
      <summary aria-label={`${label}说明`}>?</summary><p>{help}</p>
    </details></div>
    <div className="lingnet-setting-inputs">{children}</div>
  </section>
}

function NumberSetting({ label, value, min, max, fallback, disabled, commit }: {
  label: string; value: number; min: number; max: number; fallback: number; disabled?: boolean; commit: (value: number) => void
}) {
  const [draft, setDraft] = useState<string>()
  return <input type="number" aria-label={label} min={min} max={max} step={1} value={draft ?? value} disabled={disabled}
    onChange={event => setDraft(event.currentTarget.value)} onBlur={() => {
      if (draft === undefined) return
      setDraft(undefined)
      const parsed = draft ? Number(draft) : fallback
      const next = Math.min(max, Math.max(min, Math.round(Number.isFinite(parsed) ? parsed : fallback)))
      if (next !== value) commit(next)
    }} onKeyDown={event => {
      if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.blur() }
    }} />
}

export default function LingnetSidebarSettings({ api, signal, prefs, options, change, close }: {
  api: LingnetHostApi; signal: AbortSignal; prefs: SidebarPreferences; options: SidebarSettingOptions
  change: (prefs: Partial<SidebarPreferences>) => void; close: () => void
}) {
  const [runtime, setRuntime] = useState<RetrySettings>()
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [attempt, retry] = useState(0)
  const writing = useRef(false)
  const live = useRef(false)

  useEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])
  useEffect(() => {
    let open = true
    void api.getNode().then(view => {
      if (open && !signal.aborted) setRuntime(retrySettings(view.config))
    }).catch(reason => { if (open && !signal.aborted) setError(errorMessage(reason)) })
    return () => { open = false }
  }, [api, attempt, signal])

  async function update(key: keyof RetrySettings, value: number) {
    if (!runtime || !live.current || signal.aborted || writing.current || runtime[key] === value) return
    writing.current = true
    setPending(true)
    setError('')
    try {
      const view = await api.updateNode({ [key]: value })
      if (live.current && !signal.aborted) setRuntime(retrySettings(view.config))
    } catch (reason) {
      if (live.current && !signal.aborted) setError(errorMessage(reason))
    } finally {
      writing.current = false
      if (live.current && !signal.aborted) setPending(false)
    }
  }

  return <AccessDialog title="会话栏设置" closeLabel="关闭会话栏设置" onClose={close} saving={pending} actions={
    <button type="button" className="access-dialog-primary" disabled={pending} onClick={close}>完成</button>
  }>
    <div className="lingnet-sidebar-settings">
      <Setting label="生命周期" help={options.help.axis}>
        {options.axes.map(axis => <label key={axis.hours}><input type="radio" name="lingnet-axis" checked={prefs.axis === axis.hours}
          onChange={() => change({ axis: axis.hours })} />{axis.label.replace('最近 ', '')}</label>)}
      </Setting>
      <Setting label="统计" help={options.help.kind}>
        {options.spans.map(span => <label key={span.value} title={span.tip}><input type="radio" name="lingnet-span"
          checked={prefs.span === span.value} onChange={() => change({ span: span.value })} />{span.label}</label>)}
      </Setting>
      <Setting label="转速" help={options.help.spin}>
        <NumberSetting label="转速（token/圈）" value={prefs.spin} min={1} max={1000} fallback={options.spinDefault} commit={spin => change({ spin })} />
        <span>token/圈</span>
      </Setting>
      <Setting label="运行中发送" help={options.help.send}>
        <label><input type="radio" name="lingnet-send" checked={prefs.send === 'queue'} onChange={() => change({ send: 'queue' })} />排队</label>
        <label><input type="radio" name="lingnet-send" checked={prefs.send === 'steer'} onChange={() => change({ send: 'steer' })} />引导</label>
      </Setting>
      {runtime && <Setting label="自动继续" help={options.help.retry}>
        <NumberSetting label="自动继续次数" value={runtime.chat_retry_max} min={0} max={20} fallback={0}
          disabled={pending} commit={value => void update('chat_retry_max', value)} /><span>次</span>
        <NumberSetting label="重试间隔（秒）" value={runtime.chat_retry_delay_seconds} min={1} max={3600} fallback={60}
          disabled={pending} commit={value => void update('chat_retry_delay_seconds', value)} /><span>秒</span>
      </Setting>}
      {pending ? <p role="status">正在保存节点配置…</p> : !runtime && !error && <p role="status">正在读取节点配置…</p>}
      {error && <p role="alert" className="access-dialog-error">{error}{!runtime && <>
        {' '}<button type="button" onClick={() => { setError(''); retry(value => value + 1) }}>重试</button>
      </>}</p>}
    </div>
  </AccessDialog>
}
