export const layoutStorageKey = 'soul_backpack_v7_vue'
export const colors = ['#ef4444', '#3b82f6', '#10b981', '#f59e0b', '#8b5cf6', '#ec4899', '#6366f1', '#06b6d4']
export const shapes = [
  { label: '田字(4)', code: '11;11' },
  { label: '长条(4)', code: '1111' },
  { label: 'L型(4)', code: '10;10;11' },
  { label: 'T型(4)', code: '111;010' },
  { label: 'Z型(4)', code: '110;011' },
  { label: '拐角(3)', code: '11;10' },
  { label: '长条(3)', code: '111' },
  { label: '长条(2)', code: '11' },
  { label: '单点(1)', code: '1' },
  { label: '自定义', code: 'custom' },
] as const

export interface SoulItem {
  id: string
  code: string
  customVal: string
  score: number
  isCustomMode: boolean
}

export interface SoulLayout {
  rows: number
  cols: number
  items: SoulItem[]
}

export interface DefaultSoulLayout {
  rows: number
  cols: number
  items: Array<{ item_id: string; code: string; score: number }>
}

export function newSoul(code = '11;11', score = 0): SoulItem {
  return {
    id: globalThis.crypto?.randomUUID?.() ?? `soul-${Math.random().toString(36).slice(2)}`,
    code, score, customVal: '', isCustomMode: false,
  }
}

export function exampleLayout(): SoulLayout {
  return { rows: 5, cols: 6, items: [newSoul('11;11', 100), newSoul('10;10;11', 120)] }
}

export function boardSize(value: unknown, fallback: number) {
  const number = typeof value === 'string' ? Number.parseInt(value, 10) : value
  return typeof number === 'number' && Number.isInteger(number) && number > 0 ? Math.min(10, number) : fallback
}

export function itemScore(value: unknown) {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number : 0
}

function object(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? value as Record<string, unknown> : {}
}

/** Imports both the calculator's current file and the older val/custom format. */
export function parseLayout(value: unknown): SoulLayout | null {
  const { rows, cols, items } = object(value)
  if (!Array.isArray(items)) return null
  const used = new Set<string>()
  return {
    rows: boardSize(rows, 5), cols: boardSize(cols, 6),
    items: items.map(input => {
      const item = object(input)
      const legacyCustom = typeof item.custom === 'string' ? item.custom : ''
      const customVal = typeof item.customVal === 'string' ? item.customVal : legacyCustom
      const code = typeof item.code === 'string' ? item.code : item.val
      const normalized = newSoul(typeof code === 'string' && /^[01]+(?:;[01]+)*$/.test(code) ? code : '11;11', itemScore(item.score))
      if (typeof item.id === 'string' && item.id && !used.has(item.id)) normalized.id = item.id
      used.add(normalized.id)
      return {
        ...normalized, customVal,
        isCustomMode: typeof item.isCustomMode === 'boolean' ? item.isCustomMode : item.val === 'custom' || Boolean(legacyCustom),
      }
    }),
  }
}

export function projectDefault({ rows, cols, items }: DefaultSoulLayout): SoulLayout {
  const layout = parseLayout({ rows, cols, items: items.map(item => ({ ...item, id: `default-${item.item_id}` })) })
  return layout!
}

export function restoreLayout(): SoulLayout | null {
  try { return parseLayout(JSON.parse(localStorage.getItem(layoutStorageKey) ?? 'null')) } catch { return null }
}
