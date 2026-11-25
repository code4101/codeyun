import React, { useEffect, useMemo, useRef, useSyncExternalStore, type CSSProperties } from 'react'
import {
  assignWechatBotGroup, deleteWechatBotGroup, downloadWechatBotsXlsx, renameWechatBotGroup, saveWechatBotGroupOrder,
  saveWechatBotOrder, setWechatBotGroupSetting, updateWechatBot, type GroupApplyResult, type GroupField, type WechatBotRow,
} from '@/api/wechatBots'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import type { ReactRouteServices } from '@/router/reactRoute'
import { BotChatRow, BotGroupRow } from './BotRows'
import {
  buildItems, directoryLabel, DIRECT_AGENTS, dropRow, groupSequence, GROUP_PLACEHOLDER, inputWidth, newGroupName, selectWidth,
} from './layout'
import { useBotOrder } from './useBotOrder'
import { useBotSettings, useCollapsedGroups } from './useBotSettings'
import './bots.css'

const emptyRows: WechatBotRow[] = []
const emptyOrder: string[] = []
const triggerHelp = '点名：@机器人或引用机器人的消息。跟聊：点名后若干分钟内由本地模型判断是否在对机器人说话，引用群友只标识资料来源。全收：跳过明确 @ 别人的消息。机器人账号可发 @self 加空格和任务来激活。'
const locationHelp = '本机收发微信。选灵网设备时，文字任务转交该设备，在它自己的工作目录处理。'
const agentHelp = 'Codex 为各聊天使用固定会话。选中 Codex Dot 时共享你的 Dot，按聊天匹配文字回复。'

function resultMessage(result: GroupApplyResult, done: string) {
  if (result.failed.length) {
    const failures = result.failed.map(item => `${item.name}（${item.reason}）`).join('；')
    throw new Error(`${done}，${result.failed.length} 条未改：${failures}`)
  }
  return done
}

export default function WechatBots({ account }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token || !session.user?.is_superuser) return null
  return <BotWorkspace key={account.getGeneration()} />
}

function BotWorkspace() {
  const table = useRef<HTMLTableSectionElement>(null)
  const settings = useBotSettings(table)
  const groups = useCollapsedGroups()
  const download = useCatalogAction()
  const rows = settings.data?.rows ?? emptyRows
  const groupOrder = settings.data?.group_order ?? emptyOrder
  const options = settings.data?.options ?? null
  const named = useMemo(() => groupSequence(rows, groupOrder).filter(Boolean), [rows, groupOrder])
  const items = useMemo(() => buildItems(rows, groupOrder, groups.collapsed), [rows, groupOrder, groups.collapsed])
  const members = useMemo(() => {
    const result = new Map<string, WechatBotRow[]>()
    for (const row of rows) {
      if (!result.has(row.group)) result.set(row.group, [])
      result.get(row.group)?.push(row)
    }
    return result
  }, [rows])
  const busy = settings.action.busy
  const styles = {
    '--wb-location-w': `${selectWidth(['本机', GROUP_PLACEHOLDER.location, ...(options?.direct.peer ?? []).map(item => item.label)])}px`,
    '--wb-agent-w': `${selectWidth([...DIRECT_AGENTS.map(item => item.label), GROUP_PLACEHOLDER.agent])}px`,
    '--wb-trigger-w': `${selectWidth([GROUP_PLACEHOLDER.trigger, ...(options?.direct.trigger_mode ?? []).map(item => item.label)])}px`,
    '--wb-cwd-w': `${inputWidth(rows.map(row => directoryLabel(row.values.cwd ?? '')), 72, 180)}px`,
  } as CSSProperties

  useBotOrder(table, {
    items, disabled: !settings.data || busy, onDrag: settings.setDragging,
    moveRow(from, to) {
      const move = dropRow(items, rows, groupOrder, groups.collapsed, from, to)
      const row = items[from]
      if (!move || !row || row.header) return
      void settings.write(async signal => {
        const applied = move.group === row.group ? null : await assignWechatBotGroup([row.id], move.group, signal)
        await saveWechatBotOrder(move.order.map(item => item.id), signal)
        return applied ? resultMessage(applied, move.group ? `「${row.name}」已放入「${move.group}」` : `「${row.name}」已移出分组`)
          : '聊天顺序已保存'
      })
    },
    moveGroup(group, target) {
      const next = named.filter(name => name !== group)
      const index = next.indexOf(target.group)
      if (index < 0) return
      next.splice(index + Number(target.after), 0, group)
      void settings.write(async signal => {
        await saveWechatBotGroupOrder(next, signal)
        return '分组顺序已保存'
      })
    },
  })

  const { notice, dismiss } = settings.action
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(dismiss, 4000)
    return () => window.clearTimeout(timer)
  }, [dismiss, notice])

  function groupSetting(group: string, field: GroupField, value: string | number | null) {
    void settings.write(async signal => {
      const result = await setWechatBotGroupSetting(group, field, value, signal)
      return resultMessage(result, value === null ? `「${group}」已取消组设置，成员保持现值` : `「${group}」已更新 ${result.applied} 条`)
    })
  }

  function enableGroup(group: string, enabled: boolean) {
    const targets = (members.get(group) ?? []).filter(row => row.values.enabled !== enabled)
    if (!targets.length) return
    void settings.write(async signal => {
      for (const row of targets) await updateWechatBot(row.id, 'enabled', enabled, signal)
      return `「${group || '未分组'}」已${enabled ? '启用' : '停用'} ${targets.length} 条`
    })
  }

  function renameGroup(before: string, after: string) {
    void settings.write(async signal => {
      if (named.includes(after)) throw new Error(`已有分组「${after}」`)
      await renameWechatBotGroup(before, after, signal)
      if (!signal.aborted) groups.rename(before, after)
      return `已改名为「${after}」`
    })
  }

  function removeGroup(group: string) {
    if (!window.confirm(`删除分组「${group}」？成员会移到未分组，设置保持现值。`)) return
    void settings.write(async signal => {
      await deleteWechatBotGroup(group, signal)
      if (!signal.aborted) groups.rename(group)
      return `已删除分组「${group}」`
    })
  }

  function createGroup() {
    const name = newGroupName(named)
    void settings.write(async signal => {
      await saveWechatBotGroupOrder([...named, name], signal)
      return `已新建「${name}」，双击组名可改名`
    })
  }

  function exportTable() {
    void download.run(async signal => {
      const blob = await downloadWechatBotsXlsx(signal)
      if (signal.aborted) return
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = '微信机器人.xlsx'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    })
  }

  return <main className="wechat-bots-page">
    <header className="wb-actions wb-toolbar">
      <h1>微信机器人</h1>
      <button type="button" disabled={busy || !settings.data} onClick={createGroup}>新建分组</button>
      <button type="button" disabled={download.busy || busy} onClick={exportTable}>
        {download.busy ? '正在导出' : '下载 xlsx'}
      </button>
      <details className="wb-help">
        <summary>操作说明</summary>
        <p>拖动序号可排序或换组。双击组名改名，选中组头按 Delete 删组。修改组头会更新组内适用聊天，之后可单独修改。</p>
        <p>{locationHelp}{agentHelp}{triggerHelp}</p>
      </details>
    </header>
    {settings.transport && <p className="wb-transport" role="status">{settings.transport}</p>}
    {settings.loadError && <p role="alert">{settings.loadError}{' '}
      <button type="button" disabled={busy} onClick={() => void settings.reload()}>重试读取</button>
    </p>}
    {!settings.data && !settings.loadError && <p role="status">正在读取机器人配置</p>}
    {(settings.action.error || notice) && <p className="wb-feedback" role={settings.action.error ? 'alert' : 'status'}>
      {settings.action.error || notice}{' '}<button type="button" onClick={dismiss}>关闭提示</button>
    </p>}
    {download.error && <p role="alert">{download.error}</p>}
    {settings.data && !items.length && <p>暂无聊天配置</p>}
    <CatalogViewport label="微信机器人配置" className="wb-viewport" style={styles}>
      <table aria-label="微信机器人配置" className="wb-table">
        <thead><tr>{['启用', '#', '聊天', '类型', '在哪处理', '智能体', '触发档位', '工作目录', '最近回复']
          .map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody ref={table}>
          {items.map((item, index) => item.header
            ? <BotGroupRow key={item.id} item={item} index={index} options={options} busy={busy}
              settings={settings.data?.group_settings?.[item.group]} members={members.get(item.group) ?? emptyRows}
              collapsed={groups.collapsed.has(item.group)} toggle={() => groups.toggle(item.group)}
              enable={enabled => enableGroup(item.group, enabled)} rename={name => renameGroup(item.group, name)}
              remove={() => removeGroup(item.group)} setField={(field, value) => groupSetting(item.group, field, value)} />
            : <BotChatRow key={item.id} item={item} index={index} options={options} busy={busy}
              save={(field, value) => void settings.write(async signal => {
                const result = await updateWechatBot(item.id, field, value, signal)
                if (result.changed) return '已写回，下一条消息起生效'
              })} />)}
        </tbody>
      </table>
    </CatalogViewport>
  </main>
}
