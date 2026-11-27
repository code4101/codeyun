import type { FanxiuMailRecord } from '@/api/fanxiu/mail'
import type { FanxiuItemCard } from '@/api/fanxiu/items'
import { formatFanxiuGameNumber } from '../numberFormat'

export type RewardCards = Record<string, FanxiuItemCard | null>
export interface MailReward {
  item_id?: string | number
  item_name?: string
  amount?: string | number
  num?: string | number
  count?: string | number
  average_amount?: number
  icon?: string
  small_icon?: string
  text?: string
}

export function mailRewardName(item: MailReward, cards: RewardCards) {
  const id = String(item.item_id || '').trim()
  const name = String(cards[id]?.name || item.item_name || '').trim()
  return name && name !== `道具${id}` ? name : id ? `未知道具 #${id}` : '道具'
}

export const MAIL_STATUS_FILTER_STORAGE_KEY = 'fanxiu:wiki:mail-status-filter'
export const MAIL_RECORD_STATUS_FILTER_STORAGE_KEY = 'fanxiu:wiki:mail-record-status-filter'
export const MAIL_SUMMARY_STATUS_FILTER_STORAGE_KEY = 'fanxiu:wiki:mail-summary-status-filter'
export const MAIL_PAGE_SIZE_OPTIONS = [20, 50, 100, 200]
export const MAIL_MIN_PAGE_SIZE = Math.min(...MAIL_PAGE_SIZE_OPTIONS)
export const DEFAULT_MAIL_PAGE_SIZE = 20
export type MailSortKey = 'index' | 'title' | 'time' | 'status'
export type MailStatusFilter = typeof MAIL_STATUS_OPTIONS[number]['key']
type MailDesiredStatus = '锁定' | '留存' | '已领'
export type MailSubTab = 'records' | 'summary'
export const MAIL_STATUS_OPTIONS = [
  { key: 'locked', label: '锁定', status: '锁定' },
  { key: 'seen', label: '留存', status: '留存' },
  { key: 'processed', label: '已领', status: '已领' },
] as const
export const MAIL_SUB_TABS: Array<{ key: MailSubTab, label: string }> = [
  { key: 'records', label: '邮件清单' },
  { key: 'summary', label: '标题汇总' },
]
export function normalizeMailStatusFilters(value: unknown): MailStatusFilter[] {
  const valid = MAIL_STATUS_OPTIONS.map(option => option.key)
  if (Array.isArray(value)) {
    const expanded = value.flatMap((item) => {
      if (item === 'seen') return ['seen']
      if (item === 'claimed') return ['processed']
      if (item === 'deleted' || item === 'claimable' || item === 'missing' || item === 'pending') return ['seen']
      return [item]
    })
    const selected = expanded.filter((item): item is MailStatusFilter => valid.includes(item as MailStatusFilter))
    return selected.length ? Array.from(new Set(selected)) : valid
  }
  const text = String(value ?? '').trim()
  if (!text || text === 'all') return valid
  if (text === 'seen') return ['seen']
  if (text === 'claimed') return ['processed']
  if (text === 'deleted' || text === 'missing' || text === 'pending' || text === 'claimable') return ['seen']
  if (valid.includes(text as MailStatusFilter)) return [text as MailStatusFilter]
  try {
    const parsed = JSON.parse(text)
    if (Array.isArray(parsed)) return normalizeMailStatusFilters(parsed)
  } catch {
    // ignore legacy malformed preference
  }
  return valid
}

export function mailStatusKey(row: FanxiuMailRecord) {
  if (row.locked) return 'locked'
  if (row.execution_status === 'claimed' || row.execution_status === 'claimed_absent' || row.reward_getted === true || row.status === '已领') return 'processed'
  return 'seen'
}

export function mailRecordKey(row: FanxiuMailRecord) {
  return String(row.mail_key || row.id || row.mail_id || '').trim()
}

export function mailStatusLabel(value: string) {
  return MAIL_STATUS_OPTIONS.find(option => option.key === value)?.label || value || '-'
}

function mailDesiredStatus(row: FanxiuMailRecord): MailDesiredStatus {
  const status = MAIL_STATUS_OPTIONS.find(option => option.key === mailStatusKey(row))?.status
  return status === '锁定' || status === '留存' || status === '已领' ? status : '留存'
}

function mailStatusRank(status: MailDesiredStatus) {
  if (status === '锁定') return 3
  if (status === '留存') return 2
  return 1
}

export function mailTimeText(row: FanxiuMailRecord) {
  return formatMailDateTimeText(row.create_time_text) || '-'
}

export function mailTimeValue(row: FanxiuMailRecord) {
  return parseMailDateTimeText(row.create_time_text) || 0
}

function formatMailDateTime(date: Date) {
  if (!Number.isFinite(date.getTime())) return ''
  const now = new Date()
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hour = String(date.getHours()).padStart(2, '0')
  const minute = String(date.getMinutes()).padStart(2, '0')
  const time = `${hour}:${minute}`
  if (year === now.getFullYear() && date.getMonth() === now.getMonth() && date.getDate() === now.getDate()) return time
  if (year === now.getFullYear()) return `${month}/${day} ${time}`
  return `${year}/${month}/${day} ${time}`
}

function formatMailDateTimeText(value?: string) {
  const text = String(value || '').trim()
  if (!text) return ''
  const parsed = parseMailDateTimeText(text)
  if (parsed) return formatMailDateTime(new Date(parsed))
  const timeOnly = text.match(/^(\d{1,2}):(\d{1,2})(?::\d{1,2})?$/)
  if (timeOnly) return `${timeOnly[1].padStart(2, '0')}:${timeOnly[2].padStart(2, '0')}`
  return text
}

function parseMailDateTimeText(value?: string) {
  const text = String(value || '').trim()
  if (!text) return 0
  const chinese = text.match(/^(\d{4})年(\d{1,2})月(\d{1,2})日\s*(\d{1,2}):(\d{1,2})(?::\d{1,2})?/)
  if (chinese) {
    return new Date(
      Number(chinese[1]),
      Number(chinese[2]) - 1,
      Number(chinese[3]),
      Number(chinese[4]),
      Number(chinese[5]),
    ).getTime()
  }
  const isoLike = text.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})[ T](\d{1,2}):(\d{1,2})(?::\d{1,2})?/)
  if (isoLike) {
    return new Date(
      Number(isoLike[1]),
      Number(isoLike[2]) - 1,
      Number(isoLike[3]),
      Number(isoLike[4]),
      Number(isoLike[5]),
    ).getTime()
  }
  return 0
}

export function mailSortText(row: FanxiuMailRecord, key: MailSortKey) {
  if (key === 'title') return String(row.title || row.normalized_title || '')
  if (key === 'status') return mailStatusLabel(mailStatusKey(row))
  return ''
}

export function mailRewardItems(row: FanxiuMailRecord): MailReward[] {
  const payload = row.payload || {}
  const items = Array.isArray(payload.mail_rewards) ? payload.mail_rewards : []
  return items.filter(item => item && typeof item === 'object')
}

function mailRewardText(row: FanxiuMailRecord, cards: RewardCards) {
  return mailRewardItems(row).map(item => mailRewardLabel(item, cards)).filter(Boolean).join('，')
}

export function mailRewardsUnknown(row: FanxiuMailRecord) {
  const source = String(row.source || '').trim()
  const evidence = row.evidence || {}
  if (source === 'packet_orphan_action') return true
  return Boolean(evidence.orphan_action || evidence.visible_orphan_backfill)
}

export function mailRewardsEmptyText(row: FanxiuMailRecord) {
  return mailRewardsUnknown(row) ? '有附件，Runtime 明细待补齐' : '-'
}

export function mailRewardsUnknownTitle(row: FanxiuMailRecord) {
  const evidence = row.evidence || {}
  return String(evidence.orphan_action_reason || '历史记录已证明有附件，但 Runtime 尚未提供具体附件字段').trim()
}

export function mailRewardLabel(item: MailReward, cards: RewardCards) {
  const itemId = String(item.item_id || '').trim()
  const card = cards[itemId]
  const rawName = String(card?.name || item.item_name || '').trim()
  const fallbackName = itemId ? `未知道具 #${itemId}` : ''
  const name = rawName && rawName !== `道具${itemId}` ? rawName : fallbackName
  const amount = item.amount ?? item.num ?? item.count
  const amountText = amount !== undefined && amount !== null && amount !== '' ? ` x${formatFanxiuGameNumber(amount) || amount}` : ''
  return `${name || String(item.text || '').trim()}${amountText}`.trim()
}

export function mailRewardAmountText(item: MailReward) {
  const amount = item.amount ?? item.num ?? item.count
  return amount !== undefined && amount !== null && amount !== '' ? (formatFanxiuGameNumber(amount) || amount) : ''
}

export function mailContentText(row: FanxiuMailRecord) {
  const payload = row.payload || {}
  const direct = typeof payload.mail_content_text === 'string' ? payload.mail_content_text.trim() : ''
  const packet = payload.packet && typeof payload.packet === 'object' && typeof payload.packet.mail_content_text === 'string'
    ? payload.packet.mail_content_text.trim()
    : ''
  return direct || packet
}

export function mailSearchText(row: FanxiuMailRecord, cards: RewardCards) {
  return [
    row.title,
    row.normalized_title,
    row.mail_type,
    row.create_time_text,
    mailRewardText(row, cards),
    mailRewardsUnknown(row) ? '附件未知' : '',
    mailContentText(row),
    mailStatusLabel(mailStatusKey(row)),
    row.last_action_error,
    row.mail_key,
    row.mail_id,
  ].join(' ').toLowerCase()
}

export function summarizeMail(records: FanxiuMailRecord[], cards: RewardCards) {
  const groups = new Map<string, {
    title: string;
    count: number;
    initialStatusCounts: Record<MailDesiredStatus, number>;
    rewards: Map<string, { key: string; item: MailReward; count: number }>;
  }>()
  for (const row of records) {
    const title = String(row.title || row.normalized_title || '未命名邮件').trim()
    const key = title || '未命名邮件'
    let group = groups.get(key)
    if (!group) {
      group = {
        title: key,
        count: 0,
        initialStatusCounts: { 锁定: 0, 留存: 0, 已领: 0 },
        rewards: new Map(),
      }
      groups.set(key, group)
    }
    group.count += 1
    group.initialStatusCounts[mailDesiredStatus(row)] += 1
    for (const item of mailRewardItems(row)) {
      const name = mailRewardName(item, cards)
      const itemId = String(item.item_id || '').trim()
      const rewardKey = itemId || name
      const current = group.rewards.get(rewardKey) || { key: rewardKey, item: { ...item, item_name: name }, count: 0 }
      current.count += Number(item.amount ?? item.num ?? item.count ?? 1) || 1
      group.rewards.set(rewardKey, current)
    }
  }
  return Array.from(groups.values())
    .map(group => {
      const initialStatus = (['锁定', '留存', '已领'] as MailDesiredStatus[])
        .filter(status => group.initialStatusCounts[status] > 0)
        .sort((a, b) => mailStatusRank(b) - mailStatusRank(a))[0] || '留存'
      return {
        ...group,
        initialStatus,
        averageRewards: Array.from(group.rewards.values())
          .sort((a, b) => b.count - a.count || mailRewardName(a.item, cards).localeCompare(mailRewardName(b.item, cards), 'zh-Hans-CN'))
          .map(item => ({
            ...item.item,
            amount: item.count / Math.max(group.count, 1),
            average_amount: item.count / Math.max(group.count, 1),
          })),
      }
    })
    .sort((a, b) => b.count - a.count || mailStatusRank(b.initialStatus) - mailStatusRank(a.initialStatus) || a.title.localeCompare(b.title, 'zh-Hans-CN'))
}

export function mailStatusDistributionParts(counts: Record<MailDesiredStatus, number>) {
  return (['锁定', '留存', '已领'] as MailDesiredStatus[])
    .filter(status => counts[status] > 0)
    .map(status => ({ status, text: `${status}${counts[status]}` }))
}

export function mailAverageRewardAmountText(item: MailReward) {
  const value = Number(item.average_amount ?? item.amount ?? item.num ?? item.count ?? 0)
  if (!Number.isFinite(value)) return '0.00'
  if (Math.abs(value) < 1) return value.toFixed(2)
  const rounded = Math.round(value)
  return formatFanxiuGameNumber(rounded) || String(rounded)
}
