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

export async function listWechatBots(): Promise<WechatBotList> {
  const response = await api.get<WechatBotList>('/wechat-bots')
  return response.data
}

export async function saveWechatBotGroupOrder(groups: string[]): Promise<void> {
  await api.put('/wechat-bots/group-order', { groups })
}

export async function updateWechatBot(id: string, field: string, value: unknown): Promise<{ changed: boolean }> {
  const response = await api.patch<{ changed: boolean }>(`/wechat-bots/${encodeURIComponent(id)}`, { field, value })
  return response.data
}

export async function saveWechatBotOrder(ids: string[]): Promise<void> {
  await api.put('/wechat-bots/order', { ids })
}

export async function downloadWechatBotsXlsx(): Promise<Blob> {
  const response = await api.get<Blob>('/wechat-bots/xlsx', { responseType: 'blob' })
  return response.data
}

/** 放入分组（group 为空即移出）；进组后跟组。 */
export async function assignWechatBotGroup(ids: string[], group: string): Promise<GroupApplyResult> {
  const response = await api.put<GroupApplyResult>('/wechat-bots/groups/members', { ids, group })
  return response.data
}

/** 组头批量覆盖全部适用成员；value 为 null 只清除组预设。 */
export async function setWechatBotGroupSetting(group: string, field: GroupField, value: unknown): Promise<GroupApplyResult> {
  const response = await api.put<GroupApplyResult>('/wechat-bots/groups/settings', { group, field, value })
  return response.data
}

export async function renameWechatBotGroup(oldName: string, newName: string): Promise<void> {
  await api.put('/wechat-bots/groups/rename', { old: oldName, new: newName })
}

export async function deleteWechatBotGroup(name: string): Promise<void> {
  await api.delete('/wechat-bots/groups', { params: { name } })
}
