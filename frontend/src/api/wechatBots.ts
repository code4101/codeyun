import api from './index'

export interface WechatBotValues {
  enabled: boolean
  processor?: string
  wake_mode?: string
  message_routing?: boolean
  agent?: string
  wake_minutes?: number
  cwd?: string
}

export interface WechatBotRow {
  id: string
  kind: 'legacy' | 'direct'
  values: WechatBotValues
  group: string
  name: string
  chat_type: string
  system: string
  enabled: string
  status: string
  agent: string
  model: string
  router: string
  wake: string
  cwd: string
  last_message_at: string
  last_reply_at: string
}

export interface WechatBotOptions {
  legacy: { processor: string[]; wake_mode: { value: string; label: string }[] }
  direct: { agent: string[]; wake_minutes: { min: number; max: number } }
}

export interface WechatBotList {
  rows: WechatBotRow[]
  options: WechatBotOptions
  group_order: string[]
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
