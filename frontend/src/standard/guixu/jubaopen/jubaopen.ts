/**
 * 聚宝盆（破铁盆）机制记录
 *
 * - 放入两个相同物品，过月结算；游戏每月固定 30 天、一年 12 个月，
 *   结算发生在进入新月份时，并且是隔月触发一次。
 * - 默认放灵石，隔月翻倍；灵石基准与境界直接相关：
 *   炼气 70、筑基 120、结丹 200、元婴 300，化神待确认；
 *   游戏可能还有炼虚境界，数值未知。
 * - 初始 1 格；从筑基开始，每个境界可消耗特定资源再开 2 格，
 *   但开格需要额外养成，不是突破后自动获得。
 *   玩家口径的上限是 1 + 10 = 11 格（正好可以预设接下来 11 个月）。
 * - 每格对应接下来一个月放入的内容，可以留空；不填时默认按灵石计。
 */
export const REALMS = ['炼气', '筑基', '结丹', '元婴', '化神', '炼虚'] as const
export type JubaopenRealm = typeof REALMS[number]

/** 单格灵石基准；null 表示数值尚未确认。 */
export const REALM_STONE_BASE: Record<JubaopenRealm, number | null> = {
  炼气: 70,
  筑基: 120,
  结丹: 200,
  元婴: 300,
  化神: null,
  炼虚: null,
}

export const SLOT_CAP = 11
export const TOOL_VERSION = 1
export const STORAGE_KEY = 'guixu:jubaopen'
export const STONE_ITEM = '灵石'

export interface JubaopenConfig {
  realm: JubaopenRealm
  /** 已经养成的格数，1–11。 */
  unlockedSlots: number
  /** 接下来 11 个月每格放什么；空字符串表示留空。 */
  items: string[]
}

export function defaultConfig(): JubaopenConfig {
  return {
    realm: '炼气',
    unlockedSlots: 1,
    items: Array.from({ length: SLOT_CAP }, () => STONE_ITEM),
  }
}

function readConfig(value: unknown): JubaopenConfig | null {
  if (!value || typeof value !== 'object') return null
  const record = value as Record<string, unknown>
  const realm = REALMS.includes(record.realm as JubaopenRealm) ? record.realm as JubaopenRealm : null
  const unlockedSlots = record.unlockedSlots
  if (!realm || typeof unlockedSlots !== 'number' || !Number.isFinite(unlockedSlots)) return null
  if (!Array.isArray(record.items) || record.items.length !== SLOT_CAP) return null
  const items = record.items.map(item => typeof item === 'string' ? item : null)
  if (items.some(item => item === null)) return null
  return {
    realm,
    unlockedSlots: Math.min(SLOT_CAP, Math.max(1, Math.round(unlockedSlots))),
    items: items as string[],
  }
}

/** 读取本浏览器缓存；版本变化或结构损坏时回到默认值。 */
export function loadConfig(): JubaopenConfig {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return defaultConfig()
    const stored = JSON.parse(raw) as { version?: unknown; config?: unknown }
    if (stored.version !== TOOL_VERSION) return defaultConfig()
    return readConfig(stored.config) ?? defaultConfig()
  } catch {
    return defaultConfig()
  }
}

export function saveConfig(config: JubaopenConfig): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: TOOL_VERSION, config }))
  } catch {
    // 浏览器禁用存储时只保留本次会话的修改。
  }
}
