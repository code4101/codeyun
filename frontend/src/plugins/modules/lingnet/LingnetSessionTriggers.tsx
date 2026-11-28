import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { LingnetApi, SessionTrigger } from '@lingnet/apiClient'
import { newSessionTrigger, readTriggerClock, writeTriggerClock, type TriggerClock } from '@lingnet/chat/sessionTriggerEditor'
import { triggerQueueRow } from '@lingnet/chat/triggerQueue'
import './lingnetQueuedMessage.css'
import './lingnetSessionTriggers.css'

export type SessionTriggersApi = Pick<LingnetApi, 'sessionTriggers' | 'triggerTemplates' | 'saveSessionTrigger' | 'removeSessionTrigger'>

interface TriggerEditor {
  rule: SessionTrigger
  clock: TriggerClock
  template: string
}

export default function LingnetSessionTriggers({ ai, session, api, signal, readonly, active, createRequest, errorMessage }: {
  ai: string; session: string; api: SessionTriggersApi; signal: AbortSignal
  readonly: boolean; active: boolean; createRequest: number
  errorMessage(failure: unknown): string
}) {
  const [rules, setRules] = useState<SessionTrigger[]>([])
  const [templates, setTemplates] = useState<SessionTrigger[]>([])
  const [editor, setEditor] = useState<TriggerEditor | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const available = useRef(false)
  const writing = useRef(false)
  const read = useRef({ version: 0, pending: false })
  const editorVersion = useRef(0)
  const handledCreate = useRef(0)

  const load = useCallback(async (refresh = false) => {
    if (!available.current || signal.aborted || (!refresh && (read.current.pending || writing.current))) return
    const version = ++read.current.version
    read.current.pending = true
    try {
      const rows = await api.sessionTriggers(ai, session)
      if (available.current && !signal.aborted && read.current.version === version) setRules(rows)
    } catch {
      // Keep the last confirmed rule list during transient polling failures.
    } finally {
      if (read.current.version === version) read.current.pending = false
    }
  }, [ai, api, session, signal])

  useEffect(() => {
    if (!active || signal.aborted) return
    available.current = true
    void load()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void load()
    }, 10000)
    return () => {
      available.current = false
      read.current.version++
      read.current.pending = false
      window.clearInterval(timer)
    }
  }, [active, load, signal])

  const close = useCallback(() => {
    editorVersion.current++
    setEditor(null)
    setError('')
  }, [])
  useEffect(() => {
    if (!active || readonly) close()
  }, [active, readonly, close])

  const open = useCallback((source?: SessionTrigger) => {
    if (!active || readonly || signal.aborted || writing.current) return
    const rule = source ? { ...source } : newSessionTrigger(ai, session)
    const version = ++editorVersion.current
    setError('')
    setEditor({ rule, clock: readTriggerClock(rule), template: '' })
    const current = () => available.current && !signal.aborted && editorVersion.current === version
    void api.triggerTemplates().then(rows => {
      if (current()) setTemplates(rows)
    }, failure => {
      if (current()) setError(errorMessage(failure))
    })
  }, [active, ai, api, errorMessage, readonly, session, signal])
  useEffect(() => {
    if (handledCreate.current === createRequest) return
    handledCreate.current = createRequest
    open()
  }, [createRequest, open])

  function copy(source: SessionTrigger, template = editor?.template ?? '') {
    const rule = newSessionTrigger(ai, session, source)
    setEditor({ rule, clock: readTriggerClock(rule), template })
    setError('')
  }

  function chooseTemplate(template: string) {
    const source = templates.find(rule => rule.name === template)
    if (source) copy(source, template)
    else setEditor(value => value && { ...value, template })
  }

  async function write(action: () => Promise<unknown>) {
    if (!active || readonly || signal.aborted || writing.current) return
    writing.current = true
    read.current.version++
    read.current.pending = false
    setSaving(true)
    setError('')
    const version = editorVersion.current
    try {
      await action()
      if (available.current && !signal.aborted && editorVersion.current === version) close()
      await load(true)
    } catch (failure) {
      if (available.current && !signal.aborted && editorVersion.current === version) setError(errorMessage(failure))
    } finally {
      writing.current = false
      if (!signal.aborted) setSaving(false)
    }
  }

  function save(rule: SessionTrigger, clock?: TriggerClock) {
    return write(() => api.saveSessionTrigger(ai, session, {
      ...rule, mode: rule.observer ? 'engineering' : 'idle',
      schedule: clock ? writeTriggerClock(clock) : rule.schedule,
      interval_seconds: clock ? clock.minutes * 60 : rule.interval_seconds,
    }))
  }

  function remove(rule: SessionTrigger) {
    return write(() => api.removeSessionTrigger(ai, session, rule.name))
  }

  const rows = [...rules].sort((a, b) => Number(b.enabled) - Number(a.enabled) || (a.next_check || Infinity) - (b.next_check || Infinity))
  const editable = !readonly && !saving
  const showEditor = active && !readonly && !signal.aborted && editor
  return <>
    {(rows.length > 0 || (error && !showEditor)) && <div className="session-triggers">
      {rows.map(rule => {
        const item = triggerQueueRow(rule)
        const toggle = rule.enabled ? '暂停' : '恢复'
        return <div key={rule.name} className="queued lingnet-queued-row" tabIndex={0} onKeyDown={event => {
          if (!editable || event.target !== event.currentTarget || event.repeat) return
          if (event.key !== 'Delete' && event.key !== 'Enter') return
          event.stopPropagation()
          event.preventDefault()
          if (event.key === 'Delete') void remove(rule)
          else open(rule)
        }}>
          <span className="queued-state" title={item.tip}>{item.status}</span>
          <span className={`queued-text${editable ? ' editable' : ''}`}
            title={readonly ? item.text : `${item.text}\n双击编辑，Delete 删除`}
            onMouseDown={event => { if (editable && event.button === 0 && event.detail === 2) event.preventDefault() }}
            onTouchStart={event => event.stopPropagation()} onDoubleClick={event => {
              if (!editable) return
              event.preventDefault()
              event.stopPropagation()
              open(rule)
            }}>{item.text || '（空）'}</span>
          {editable && <span className="queued-tools">
            <span className="lingnet-queued-comments-slot">
              <button type="button" className="trigger-toggle" title={toggle} aria-label={`${toggle}${rule.label}`}
                onClick={event => { event.stopPropagation(); void save({ ...rule, enabled: !rule.enabled }) }}>
                <svg viewBox="0 0 16 16" aria-hidden="true">{rule.enabled
                  ? <><rect x="4" y="3" width="2.5" height="10" rx=".6" /><rect x="9.5" y="3" width="2.5" height="10" rx=".6" /></>
                  : <path d="M5 3 13 8 5 13Z" />}</svg>
              </button>
            </span>
            <button type="button" aria-label="删除排队提问" title="删除" onClick={() => void remove(rule)}>✕</button>
          </span>}
        </div>
      })}
      {error && !showEditor && <p className="trigger-error" role="alert">{error}</p>}
    </div>}
    {showEditor && createPortal(<TriggerDialog editor={editor} templates={templates} error={error} saving={saving} close={close}
      updateRule={patch => setEditor(value => value && { ...value, rule: { ...value.rule, ...patch } })}
      updateClock={patch => setEditor(value => value && { ...value, clock: { ...value.clock, ...patch } })}
      chooseTemplate={chooseTemplate} copy={() => copy(editor.rule)} save={() => void save(editor.rule, editor.clock)} />, document.body)}
  </>
}

function TriggerDialog({ editor, templates, error, saving, close, updateRule, updateClock, chooseTemplate, copy, save }: {
  editor: TriggerEditor; templates: SessionTrigger[]; error: string; saving: boolean
  close(): void; updateRule(patch: Partial<SessionTrigger>): void; updateClock(patch: Partial<TriggerClock>): void
  chooseTemplate(name: string): void; copy(): void; save(): void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const { rule, clock, template } = editor
  useLayoutEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => node?.close()
  }, [])

  return <dialog className="lingnet-trigger-dialog" ref={dialog} aria-labelledby={title}
    onCancel={event => { event.preventDefault(); close() }}
    onClick={event => { if (event.target === event.currentTarget) close() }}>
    <div className="trigger-panel">
      <header><h2 id={title}>定时入队规则</h2><button type="button" aria-label="关闭此对话框" onClick={close}>
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8m0-8-8 8" /></svg>
      </button></header>
      <form className="trigger-editor" onSubmit={event => { event.preventDefault(); save() }}>
        {templates.length > 0 && <label>从已有规则复制<select value={template} onChange={event => chooseTemplate(event.currentTarget.value)}>
          <option value="">新建规则</option>
          {templates.map(item => <option key={item.name} value={item.name}>{item.label}</option>)}
        </select></label>}
        <label>名称<input value={rule.label} onChange={event => updateRule({ label: event.currentTarget.value })}
          required maxLength={100} /></label>
        <div className="timing">
          <label>时间规则<select value={clock.kind} onChange={event => updateClock({ kind: event.currentTarget.value as TriggerClock['kind'] })}>
            <option value="idle">空闲后计时</option><option value="interval">固定间隔</option><option value="once">一次性时间</option>
            <option value="cron">日历周期（Cron）</option><option value="event">仅事件触发</option>
          </select></label>
          {(clock.kind === 'idle' || clock.kind === 'interval') && <label>间隔（分钟）
            <input value={clock.minutes || ''} onChange={event => updateClock({ minutes: Number(event.currentTarget.value) })}
              type="number" min="1" max="10080" step="1" required />
          </label>}
        </div>
        {(clock.kind === 'interval' || clock.kind === 'once') && <label>
          {clock.kind === 'interval' ? '起算时刻（本地时间）' : '执行时刻（本地时间）'}
          <input value={clock.anchor} onChange={event => updateClock({ anchor: event.currentTarget.value })}
            type="datetime-local" step="1" required />
          {clock.kind === 'once' && <small>到点入队一次；已有工作完成后执行。修改日期可安排下一次。</small>}
        </label>}
        {clock.kind === 'cron' && <>
          <label>Cron 表达式<input value={clock.cron} onChange={event => updateClock({ cron: event.currentTarget.value })}
            required placeholder="0 */2 * * *" /><small>分 时 日 月 星期；0 */2 * * * 表示每两小时整点。星期使用 mon 到 sun。</small></label>
          {clock.timezone !== 'Asia/Shanghai' && <label>时区
            <input value={clock.timezone} onChange={event => updateClock({ timezone: event.currentTarget.value })} required />
          </label>}
        </>}
        <label>业务观察器（可选）<input value={rule.observer} onChange={event => updateRule({ observer: event.currentTarget.value })}
          placeholder="留空则直接按时间规则执行；例如：凡修" /></label>
        <label>定时提交的消息<textarea value={rule.message} onChange={event => updateRule({ message: event.currentTarget.value })}
          rows={6} required maxLength={30000} /></label>
        {(rule.observer || clock.kind === 'event') && <label>事件消息模板
          <textarea value={rule.event_template} onChange={event => updateRule({ event_template: event.currentTarget.value })}
            rows={4} maxLength={30000} /><small>用 {'{reason}'} 放入事件详情。</small>
        </label>}
        <label className="enabled">
          <input checked={rule.enabled} onChange={event => updateRule({ enabled: event.currentTarget.checked })} type="checkbox" />启用此规则
        </label>
        <p className="note">已有工作先执行；错过多个时点合并为一次检查。固定间隔和日历时间保持原时间表，空闲计时在工作结束后重新开始。复制的新规则默认暂停。</p>
        {error && <p className="trigger-error" role="alert">{error}</p>}
        <div className="actions">
          <button type="button" onClick={copy} disabled={saving}>复制为新规则</button><button type="button" onClick={close}>取消</button>
          <button className="primary" type="submit" disabled={saving}>{saving ? '保存中…' : '保存'}</button>
        </div>
      </form>
    </div>
  </dialog>
}
