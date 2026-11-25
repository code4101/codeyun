import React, { useLayoutEffect, useRef, useState } from 'react'
import type { GroupField, WechatBotGroupSettings, WechatBotOptions, WechatBotRow } from '@/api/wechatBots'
import { BotSelect, BotValueDialog, TriggerField, agents, peers } from './BotFields'
import { directoryLabel, groupOrderLabel, GROUP_PLACEHOLDER, LOCAL_PEER, type GroupHeader, type RowItem } from './layout'

export function BotChatRow({ item, index, options, busy, save }: {
  item: RowItem<WechatBotRow>; index: number; options: WechatBotOptions | null; busy: boolean
  save: (field: string, value: unknown) => void
}) {
  const { values } = item
  const [folder, setFolder] = useState<string | null>(null)
  return <tr data-bot-index={index} className={values.enabled ? undefined : 'wb-disabled-row'} aria-label={item.name}>
    <td><input type="checkbox" aria-label={`启用 ${item.name}`} checked={values.enabled} disabled={busy}
      onChange={event => save('enabled', event.currentTarget.checked)} /></td>
    <td><button className="wb-grip" type="button" disabled={busy} aria-label={`拖动 ${item.name}`}
      title="拖动排序或换组">{item.indexInGroup + 1}</button></td>
    <td className="wb-chat-name" title={item.name}>{item.name}</td>
    <td>{item.chat_type}</td>
    <td>{values.agent === 'dot' ? <span title="当前支持文字消息">Dot</span>
      : <BotSelect label={`${item.name} 处理位置`} className="wb-location" choices={peers(options)}
        value={values.peer || LOCAL_PEER} disabled={busy} onChange={value => save('peer', value === LOCAL_PEER ? '' : value)} />}</td>
    <td><BotSelect label={`${item.name} 智能体`} className="wb-agent" choices={agents(options)}
      value={values.agent} disabled={busy} onChange={value => { if (value) save('agent', value) }} /></td>
    <td><TriggerField label={`${item.name} 触发档位`} choices={options?.[item.kind].trigger_mode ?? []}
      mode={values.trigger_mode} minutes={values.follow_minutes} disabled={busy}
      changeMode={mode => { if (mode) save('trigger_mode', mode) }} changeMinutes={value => save('follow_minutes', value)} /></td>
    <td>
      <button type="button" className="wb-folder" aria-label={`${item.name} 工作目录`}
        disabled={busy || !!values.peer} title={values.peer ? '对方使用自己的工作目录' : values.cwd}
        onClick={() => setFolder(values.cwd ?? '')}>{values.peer ? '对方默认' : directoryLabel(values.cwd ?? '')}</button>
      {folder !== null && <BotValueDialog label="完整工作目录" onClose={() => setFolder(null)} onSubmit={() => {
        if (!folder.trim()) return
        setFolder(null)
        save('cwd', folder.trim())
      }}>
        <label>路径 <input autoFocus required value={folder} onChange={event => setFolder(event.currentTarget.value)} /></label>
      </BotValueDialog>}
    </td>
    <td>
      {item.last_reply_at ? <time>{item.last_reply_at}</time> : (!item.status || item.status === '空闲') && <span>暂无回复</span>}
      {item.status && item.status !== '空闲' && <span className="wb-reply-status" title={item.status}>{item.status}</span>}
    </td>
  </tr>
}

export function BotGroupRow({ item, index, options, settings, members, collapsed, busy, toggle, enable, rename, remove, setField }: {
  item: GroupHeader; index: number; options: WechatBotOptions | null; settings?: WechatBotGroupSettings
  members: WechatBotRow[]; collapsed: boolean; busy: boolean; toggle: () => void
  enable: (enabled: boolean) => void; rename: (name: string) => void; remove: () => void
  setField: (field: GroupField, value: string | number | null) => void
}) {
  const label = item.group || '未分组'
  const [draft, setDraft] = useState<string | null>(null)
  const editing = useRef(false)
  const text = useRef<HTMLInputElement>(null)
  const check = useRef<HTMLInputElement>(null)
  const enabled = members.filter(row => row.values.enabled).length
  const all = enabled > 0 && enabled === members.length
  const configurable = members.some(row => row.chat_type !== '私聊')
  const peer = typeof settings?.peer === 'string' ? settings.peer || LOCAL_PEER : undefined
  const agent = typeof settings?.agent === 'string' ? settings.agent : undefined
  const mode = typeof settings?.trigger_mode === 'string' ? settings.trigger_mode : undefined
  const minutes = Number(settings?.follow_minutes) || undefined

  useLayoutEffect(() => {
    if (check.current) check.current.indeterminate = enabled > 0 && !all
  }, [enabled, all])

  function beginRename() {
    if (!item.group || busy) return
    editing.current = true
    setDraft(item.group)
  }
  useLayoutEffect(() => {
    if (text.current && document.activeElement !== text.current) {
      text.current.focus()
      text.current.select()
    }
  }, [draft])
  function commitRename() {
    if (!editing.current) return
    editing.current = false
    setDraft(null)
    const value = draft?.trim()
    if (value && value !== item.group && !busy) rename(value)
  }

  return <tr className="wb-group" tabIndex={0} data-bot-index={index} aria-label={`${label} 分组`}
    onKeyDown={event => {
      if (event.currentTarget === event.target && event.key === 'Delete' && item.group && !busy) {
        event.preventDefault()
        remove()
      }
    }}>
    <td><input ref={check} type="checkbox" checked={all} aria-label={`统一启停 ${label}`}
      disabled={busy || members.length === 0} onChange={event => enable(event.currentTarget.checked)} /></td>
    <td>{item.group && <button type="button" className="wb-grip" aria-label={`拖动 ${label} 分组`}
      disabled={busy} title="拖动调整分组顺序">{groupOrderLabel(item.position)}</button>}</td>
    <th scope="row" colSpan={2}>
      <div className="wb-actions">
        <button type="button" aria-expanded={!collapsed} aria-label={`${collapsed ? '展开' : '收起'} ${label}`} onClick={toggle}>
          {collapsed ? '›' : '⌄'}
        </button>
        {draft !== null ? <input className="wb-rename" ref={text} aria-label="分组名称" value={draft}
          onChange={event => setDraft(event.currentTarget.value)} onBlur={commitRename} onKeyDown={event => {
            if (event.key === 'Enter') { event.preventDefault(); commitRename() }
            if (event.key === 'Escape') { editing.current = false; setDraft(null) }
          }} /> : <span className="wb-group-name" onClick={toggle} onDoubleClick={beginRename}
          title={item.group ? '双击改名，选中组头按 Delete 删除' : undefined}>{label}</span>}
        <small>{item.count} 条</small>
      </div>
    </th>
    <td>{item.group && <BotSelect label={`${label} 分组处理位置`} className="wb-location" choices={peers(options)}
      value={peer} batch={GROUP_PLACEHOLDER.location} disabled={busy}
      onChange={value => setField('peer', value === LOCAL_PEER ? '' : value)} />}</td>
    <td>{item.group && <BotSelect label={`${label} 分组智能体`} className="wb-agent" choices={agents(options)}
      value={agent} batch={GROUP_PLACEHOLDER.agent} disabled={busy} onChange={value => setField('agent', value)} />}</td>
    <td>{item.group && configurable && <TriggerField label={`${label} 分组触发档位`} choices={options?.direct.trigger_mode ?? []}
      mode={mode} minutes={minutes} batch={GROUP_PLACEHOLDER.trigger} disabled={busy}
      changeMode={value => setField('trigger_mode', value)} changeMinutes={value => setField('follow_minutes', value)} />}</td>
    <td colSpan={2} />
  </tr>
}
