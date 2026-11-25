import api from './index'

export interface WechatBotValues {
  enabled: boolean
  trigger_mode?: 'mention' | 'follow' | 'all'
  follow_minutes?: number
  agent?: string
  /** 转交的灵网对端 id；空为本机处理 */
  peer?: string
  cwd?: string
}

export interface WechatBotRow {
  id: string
  kind: 'direct'
  values: WechatBotValues
  group: string
  name: string
  chat_type: string
  enabled: string
  status: string
  agent: string
  model: string
  router: string
  wake: string
  cwd: string
  last_reply_at: string
}

export type GroupField = 'trigger_mode' | 'follow_minutes' | 'agent' | 'peer'
export type WechatBotGroupSettings = Partial<Record<GroupField, string | number>>

export interface WechatBotOptions {
  direct: { agent: string[]; peer: { value: string; label: string }[]; trigger_mode: { value: string; label: string }[]; follow_minutes: { min: number; max: number } }
}

export interface WechatBotList {
  rows: WechatBotRow[]
  options: WechatBotOptions
  group_order: string[]
  group_settings: Record<string, WechatBotGroupSettings>
}

export interface GroupApplyResult {
  applied: number
  failed: { id: string; name: string; reason: string }[]
  moved?: number
}

export async function listWechatBots(signal?: AbortSignal): Promise<WechatBotList> {
  const response = await api.get<WechatBotList>('/wechat-bots', { signal })
  return response.data
}

export async function wechatTransportWarning(signal?: AbortSignal): Promise<string> {
  const { data } = await api.get<{ findings: { code: string; detail: string }[] }>('/wechat-archive/agent/diagnostics', { signal })
  const labels: Record<string, string> = {
    service_stopped: '机器人服务未运行，当前无法自动收发微信。',
    native_transport_unavailable: '微信进程不可用，当前无法实时收发。',
    account_identity_unverified: '机器人账号在线身份尚未核验，当前无法确认实时收发；请检查该账号的微信登录状态。',
    listener_failed: '微信消息接收失败：',
    archive_poll_stale: '微信归档轮询已过期，当前无法确认实时收消息。',
  }
  for (const [code, label] of Object.entries(labels)) {
    const finding = data.findings.find((item) => item.code === code)
    if (finding) return label + (code === 'listener_failed' ? finding.detail : '')
  }
  return ''
}

export async function saveWechatBotGroupOrder(groups: string[], signal?: AbortSignal): Promise<void> {
  await api.put('/wechat-bots/group-order', { groups }, { signal })
}

export async function updateWechatBot(id: string, field: string, value: unknown, signal?: AbortSignal): Promise<{ changed: boolean }> {
  const response = await api.patch<{ changed: boolean }>(`/wechat-bots/${encodeURIComponent(id)}`, { field, value }, { signal })
  return response.data
}

export async function saveWechatBotOrder(ids: string[], signal?: AbortSignal): Promise<void> {
  await api.put('/wechat-bots/order', { ids }, { signal })
}

export async function downloadWechatBotsXlsx(signal?: AbortSignal): Promise<Blob> {
  const response = await api.get<Blob>('/wechat-bots/xlsx', { responseType: 'blob', signal })
  return response.data
}

/** 放入分组（group 为空即移出）；进组后跟组。 */
export async function assignWechatBotGroup(ids: string[], group: string, signal?: AbortSignal): Promise<GroupApplyResult> {
  const response = await api.put<GroupApplyResult>('/wechat-bots/groups/members', { ids, group }, { signal })
  return response.data
}

/** 组头批量覆盖全部适用成员；value 为 null 只清除组预设。 */
export async function setWechatBotGroupSetting(group: string, field: GroupField, value: unknown, signal?: AbortSignal): Promise<GroupApplyResult> {
  const response = await api.put<GroupApplyResult>('/wechat-bots/groups/settings', { group, field, value }, { signal })
  return response.data
}

export async function renameWechatBotGroup(oldName: string, newName: string, signal?: AbortSignal): Promise<void> {
  await api.put('/wechat-bots/groups/rename', { old: oldName, new: newName }, { signal })
}

export async function deleteWechatBotGroup(name: string, signal?: AbortSignal): Promise<void> {
  await api.delete('/wechat-bots/groups', { params: { name }, signal })
}
