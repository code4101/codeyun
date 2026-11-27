import type { FanxiuStorageBagItem } from '@/api/fanxiu/storageBag'
import { formatChineseCompactNumber } from '../numberFormat'

export const STORAGE_BAG_FILTER_STORAGE_KEY = 'fanxiu:wiki:storage-bag-runtime-filter:v1'

export const STORAGE_BAG_PAGE_SIZE_OPTIONS = [20, 50, 100, 200]
export const STORAGE_BAG_MAIN_GROUPS = [
  { key: 'all', label: '全部' },
  { key: 'resource', label: '资源' },
  { key: 'activity', label: '活动' },
  { key: 'other', label: '其他' },
] as const
const STORAGE_BAG_RESOURCE_GROUPS = ['仙花', '炼丹', '淬体', '灵兽', '洗灵', '装备'] as const
const STORAGE_BAG_ACTIVITY_GROUPS = ['魔道', '云梦', '兽渊', '虚天', '下棋'] as const

export type StorageBagSortKey = 'atlas_order' | 'base_id' | 'name' | 'num' | 'average_yield' | 'auto_claim' | 'type' | 'friendship'
export function normalizeStorageBagMainGroup(value: unknown) {
  const text = String(value ?? '').trim()
  return STORAGE_BAG_MAIN_GROUPS.some(group => group.key === text) ? text : 'all'
}

export function normalizeStorageBagSubGroup(mainGroup: string, value: unknown) {
  const text = String(value ?? '').trim()
  if (text === '鲜花') return '仙花'
  if (mainGroup === 'resource') {
    return STORAGE_BAG_RESOURCE_GROUPS.includes(text as typeof STORAGE_BAG_RESOURCE_GROUPS[number]) ? text : ''
  }
  if (mainGroup === 'activity') {
    return STORAGE_BAG_ACTIVITY_GROUPS.includes(text as typeof STORAGE_BAG_ACTIVITY_GROUPS[number]) ? text : ''
  }
  if (mainGroup === 'other') return text
  return ''
}

export function normalizeStorageBagSortKey(value: unknown): StorageBagSortKey {
  const text = String(value || '') as StorageBagSortKey
  return ['atlas_order', 'base_id', 'name', 'num', 'average_yield', 'auto_claim', 'type', 'friendship'].includes(text)
    ? text
    : 'atlas_order'
}


export function storageBagQualityClass(row: FanxiuStorageBagItem) {
  const quality = String(row?.item?.quality_name || '')
  if (quality.includes('彩')) return 'quality-colorful'
  if (quality.includes('红')) return 'quality-red'
  if (quality.includes('橙')) return 'quality-orange'
  if (quality.includes('黄') || quality.includes('金')) return 'quality-yellow'
  if (quality.includes('紫')) return 'quality-purple'
  if (quality.includes('蓝')) return 'quality-blue'
  if (quality.includes('绿')) return 'quality-green'
  if (quality.includes('白')) return 'quality-white'
  return 'quality-unknown'
}


export function storageBagText(row: FanxiuStorageBagItem) {
  const item = row?.item || {}
  return [
    row?.base_id,
    row?.instance_id,
    item?.item_id,
    item?.name,
    item?.quality_name,
    item?.type_name,
    item?.description,
    item?.effect_description,
    item?.effect_detail_preview,
    row?.average_yield,
    row?.note,
  ].join(' ')
}

function storageBagOtherSubGroup(row: FanxiuStorageBagItem) {
  return String(row?.item?.type_name || '').trim() || '未分类'
}

export function storageBagFriendshipValue(row: FanxiuStorageBagItem) {
  const text = storageBagText(row)
  const match = text.match(/(?:提升|增加|获得)\s*([0-9]+(?:\.[0-9]+)?)\s*点?\s*(?:友好度|好感度)/)
  if (!match) return 0
  const value = Number(match[1])
  return Number.isFinite(value) && value > 0 ? value : 0
}

export function storageBagTotalFriendshipValue(row: FanxiuStorageBagItem) {
  const friendship = storageBagFriendshipValue(row)
  const count = Number(row?.num)
  return friendship > 0 && Number.isFinite(count) ? friendship * count : 0
}


export function classifyStorageBagItem(row: FanxiuStorageBagItem) {
  const item = row?.item || {}
  const typeName = String(item.type_name || '')
  const text = storageBagText(row)

  if (/魔道|魔王|慑魔|镇魔|追命索/.test(text)) return { main: 'activity', sub: '魔道' }
  if (/云梦/.test(text)) return { main: 'activity', sub: '云梦' }
  if (/兽渊/.test(text)) return { main: 'activity', sub: '兽渊' }
  if (/虚天/.test(text)) return { main: 'activity', sub: '虚天' }
  if (/弈技|棋|妙手|天元|半子/.test(text)) return { main: 'activity', sub: '下棋' }

  if (storageBagFriendshipValue(row) > 0) return { main: 'resource', sub: '仙花' }
  if (/自选匣|宝匣|礼包|[^仙]匣|残页|残篇|碎片|悟境|心悟石|悟道石|悟仙石|悟技符|升阶心得|仙玉|铸形元魄/.test(text)) return { main: 'other', sub: storageBagOtherSubGroup(row) }
  if (/可用于炼制|炼制丹药|炼丹|灵草|天雷竹|火树|堕天松|灵眼神树|蟠桃|玄玉葫芦|冥焰果|木铃花|墨玉鳞|碧灵枝|涅槃净莲|净莲|九焰果|坤元土灵碎片|玉髓芝|青罗枝|赤凰花|金阳芝|青冥鹤唳果/.test(text)) return { main: 'resource', sub: '炼丹' }
  if (/灵兽|饲灵|兽神|天凰/.test(text)) return { main: 'resource', sub: '灵兽' }
  if (/洗灵/.test(text)) return { main: 'resource', sub: '洗灵' }
  if (['剑纹', '魂晶', '神兵部件'].includes(typeName) || /剑纹|魂晶|神兵部件/.test(text)) return { main: 'other', sub: storageBagOtherSubGroup(row) }
  if (typeName === '材料' && /装备|玄铁|灵环|气铠|神兵|鞘|炉|图/.test(text)) return { main: 'resource', sub: '装备' }
  if (typeName === '丹药' || /淬体|精魄|神火|龙髓|宝魄|惊蛰|圣焰|火种|金蛟|建木/.test(text)) return { main: 'resource', sub: '淬体' }

  return { main: 'other', sub: storageBagOtherSubGroup(row) }
}

export function countStorageBagGroups(rows: FanxiuStorageBagItem[]) {
  const main: Record<string, number> = { all: rows.length, resource: 0, activity: 0, other: 0 }
  const sub: Record<string, number> = {}
  for (const row of rows) {
    const group = classifyStorageBagItem(row)
    main[group.main] = (main[group.main] || 0) + 1
    sub[`${group.main}:${group.sub}`] = (sub[`${group.main}:${group.sub}`] || 0) + 1
  }
  return { main, sub }
}

export function getStorageBagSubGroupOptions(mainGroup: string, counts: ReturnType<typeof countStorageBagGroups>): string[] {
  if (mainGroup === 'resource') return [...STORAGE_BAG_RESOURCE_GROUPS]
  if (mainGroup === 'activity') return [...STORAGE_BAG_ACTIVITY_GROUPS]
  if (mainGroup === 'other') {
    return Object.entries(counts.sub)
      .filter(([key]) => key.startsWith('other:'))
      .map(([key, count]) => ({ label: key.slice('other:'.length), count }))
      .sort((left, right) => right.count - left.count || left.label.localeCompare(right.label, 'zh-Hans-CN'))
      .map(item => item.label)
  }
  return []
}

export function resolveStorageBagSubGroup(mainGroup: string, options: string[], preferredSubGroup = '') {
  if (!options.length) return ''
  const normalizedPreferred = normalizeStorageBagSubGroup(mainGroup, preferredSubGroup)
  if (normalizedPreferred && options.includes(normalizedPreferred)) return normalizedPreferred
  return options[0] || ''
}


function storageBagNumericSortValue(row: FanxiuStorageBagItem, key: StorageBagSortKey) {
  if (key === 'atlas_order') return Number(row?.atlas_order) || 0
  if (key === 'base_id') return Number(row?.base_id) || 0
  if (key === 'num') return Number(row?.num) || 0
  if (key === 'auto_claim') return row?.auto_claim === true ? 1 : 0
  if (key === 'friendship') return storageBagFriendshipValue(row)
  return 0
}

export function sortStorageBagItems(rows: FanxiuStorageBagItem[], key: StorageBagSortKey, order: 'asc' | 'desc') {
  return [...rows].sort((a, b) => {
    let diff = 0
    if (key === 'name') {
      diff = String(storageBagItemName(a)).localeCompare(String(storageBagItemName(b)), 'zh-Hans-CN')
    } else if (key === 'average_yield') {
      diff = String(a?.average_yield || '').localeCompare(String(b?.average_yield || ''), 'zh-Hans-CN')
    } else if (key === 'type') {
      diff = String(a?.item?.type_name || '').localeCompare(String(b?.item?.type_name || ''), 'zh-Hans-CN')
    } else {
      diff = storageBagNumericSortValue(a, key) - storageBagNumericSortValue(b, key)
    }
    if (order === 'desc') diff *= -1
    return diff || Number(a?.atlas_order || 0) - Number(b?.atlas_order || 0)
  })
}


export function formatStorageBagValue(value: unknown) {
  if (value === null || value === undefined || value === '') return '-'
  if (typeof value === 'number') return formatChineseCompactNumber(value)
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

export function storageBagItemName(row: FanxiuStorageBagItem) {
  return row?.item?.name || row?.name || row?.base_id || row?.item_id || '-'
}

export function storageBagItemId(row: FanxiuStorageBagItem) {
  return row?.base_id || row?.item?.item_id || row?.item_id || ''
}


export function storageBagDefaultSortOrder(key: StorageBagSortKey): 'asc' | 'desc' {
  return ['num', 'auto_claim', 'friendship'].includes(key) ? 'desc' : 'asc'
}


export function formatStorageBagTime(value: string) {
  const match = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})/)
  if (!match) return value || '-'
  const now = new Date()
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const time = `${match[4]}:${match[5]}:${match[6]}`
  if (year === now.getFullYear() && month === now.getMonth() + 1 && day === now.getDate()) return time
  if (year === now.getFullYear()) return `${match[2]}-${match[3]} ${time}`
  return `${match[1]}-${match[2]}-${match[3]} ${time}`
}
