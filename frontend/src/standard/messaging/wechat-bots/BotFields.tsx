import React, { useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import type { WechatBotOptions } from '@/api/wechatBots'
import { DIRECT_AGENTS, LOCAL_PEER, type Choice } from './layout'

const clearValue = '__clear_group_setting__'

export function peers(options: WechatBotOptions | null): Choice[] {
  return [{ value: LOCAL_PEER, label: '本机' }, ...(options?.direct.peer ?? [])]
}

export function agents(options: WechatBotOptions | null) {
  return DIRECT_AGENTS.filter(item => options?.direct.agent.includes(item.value))
}

export function BotSelect({ label, choices, value, disabled, onChange, batch, className }: {
  label: string; choices: Choice[]; value?: string; disabled: boolean
  onChange: (value: string | null) => void; batch?: string; className?: string
}) {
  const chosen = choices.find(choice => choice.value === value)
  return <select className={className} aria-label={label} value={batch ? '' : value || ''} disabled={disabled}
    onChange={event => onChange(event.currentTarget.value === clearValue ? null : event.currentTarget.value)}>
    {batch ? <option value="" disabled>{chosen?.label || value || batch}</option>
      : !chosen && <option value={value || ''} disabled>{value || '—'}</option>}
    {choices.map(choice => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
    {batch && value !== undefined && <option value={clearValue}>取消组设置</option>}
  </select>
}

export function BotValueDialog({ label, onClose, onSubmit, children }: {
  label: string; onClose: () => void; onSubmit: (event: FormEvent<HTMLFormElement>) => void; children: ReactNode
}) {
  const node = useRef<HTMLDialogElement>(null)
  const title = useId()
  useLayoutEffect(() => {
    const popup = node.current
    popup?.showModal()
    return () => { if (popup?.open) popup.close() }
  }, [])

  return <dialog ref={node} className="wb-dialog" aria-labelledby={title} onClose={event => {
    if (!event.currentTarget.open) onClose()
  }}>
    <h2 id={title}>{label}</h2>
    <form onSubmit={event => { event.preventDefault(); onSubmit(event) }}>
      {children}
      <div className="wb-actions">
        <button type="button" onClick={() => node.current?.close()}>取消</button>
        <button type="submit">保存</button>
      </div>
    </form>
  </dialog>
}

export function TriggerField({ label, mode, minutes, choices, disabled, batch, changeMode, changeMinutes }: {
  label: string; mode?: string; minutes?: number; choices: Choice[]; disabled: boolean; batch?: string
  changeMode: (mode: string | null) => void; changeMinutes: (minutes: number) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  return <div className="wb-actions">
    <BotSelect label={label} value={mode} choices={choices} className="wb-trigger"
      disabled={disabled} onChange={changeMode} batch={batch} />
    {mode === 'follow' && <button type="button" disabled={disabled} onClick={() => setDraft(String(minutes ?? 10))}>
      {minutes ?? 10} 分钟
    </button>}
    {draft !== null && <BotValueDialog label="跟聊时长" onClose={() => setDraft(null)} onSubmit={() => {
      setDraft(null)
      changeMinutes(Number(draft))
    }}>
      <label>时长（分钟） <input type="number" required min={1} max={1440} step={1}
        value={draft} onChange={event => setDraft(event.currentTarget.value)} /></label>
    </BotValueDialog>}
  </div>
}
