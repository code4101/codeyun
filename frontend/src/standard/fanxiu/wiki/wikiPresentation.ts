export const ATTR_LABELS: Record<string, string> = {
  MAXHP: '气血',
  MAXMP: '法力',
  ATTACK: '攻击',
  DEFENSE: '防御',
  ENDURANCE: '体魄',
  INTELLIGENCE: '神识',
  STRENGTH: '力道',
  AGILITY: '身法',
  CELESTIAL_POWER: '仙灵',
  EVIL_POWER: '邪灵',
  SWORD_POWER: '剑道',
  DAMON_POWER: '魔道',
}

export function compactText(value: string | undefined, limit = 120) {
  const text = String(value || '').replace(/\s+/g, ' ').trim()
  return text.length <= limit ? text : `${text.slice(0, limit).trimEnd()}...`
}

export function uniqueLabels(values: Array<unknown>) {
  return Array.from(new Set(
    values
      .map(value => String(value ?? '').trim())
      .filter(Boolean),
  ))
}

export function formatByteSize(value: string | number | null | undefined) {
  const bytes = Number(value)
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

export function assetCatalogPage<Row>(result: {
  rows: Row[]; filtered: number; total: number
  stats?: { query_asset_groups?: Record<string, number>; asset_groups?: Record<string, number>; query_total?: number; prefiltered?: number }
}) {
  const { rows, filtered, total, stats } = result
  return { items: rows, total: filtered, prefiltered: stats?.prefiltered,
    groupCounts: { ...(stats?.query_asset_groups ?? stats?.asset_groups), '': stats?.query_total ?? filtered ?? total } }
}

export function formatCountLabel(value: unknown, label: string) {
  const count = Number(value)
  return Number.isFinite(count) && count > 0 ? `${label} ${count}` : ''
}

export function splitFanxiuList(value: unknown, limit = 4) {
  return String(value || '')
    .split('、')
    .map(item => item.trim())
    .filter(Boolean)
    .slice(0, limit)
}

export function formatRawValue(value: unknown) {
  if (value === null || value === undefined || value === '') return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}
