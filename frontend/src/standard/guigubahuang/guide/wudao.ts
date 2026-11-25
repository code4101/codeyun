import type { FieldModifier, GuigubahuangGuide, WudaoAttribute } from '@/api/guigubahuang'

export const soulsKey = 'guigubahuang:guide:souls'
type Wudao = GuigubahuangGuide['wudao']
const defaults = [['火', '土', '木'], ['火', '土', '木'], ['土', '火', '木']]

export const parameters = [
  ['dp_max', '道力', '道力上限', ''], ['charge_seconds', '蓄力', '蓄力', '秒'], ['dp_cost', '消耗', '消耗', ''],
  ['duration_seconds', '持续', '持续', '秒'], ['cooldown_seconds', '冷却', '冷却', '秒'], ['range', '范围', '范围', ''],
] as const satisfies ReadonlyArray<readonly [keyof FieldModifier, string, string, string]>

export function modifierText(item: WudaoAttribute) {
  return parameters.flatMap(([key, , label, unit]) => {
    const amount = item.modifier[key]
    return amount === undefined ? [] : [`${label}${amount > 0 ? '+' : ''}${amount}${unit}`]
  }).join(' · ')
}

function normalizeSoul(row: unknown, attributes: readonly string[]) {
  const valid = Array.isArray(row) ? row.filter(name => typeof name === 'string' && attributes.includes(name)) : []
  return [...new Set([...valid, ...attributes])].slice(0, 3)
}

export function readSouls(attributes: readonly string[]) {
  let rows: unknown = null
  try { rows = JSON.parse(localStorage.getItem(soulsKey) ?? 'null') } catch { /* Restore the default plan. */ }
  return (Array.isArray(rows) && rows.length === 3 ? rows : defaults).map(row => normalizeSoul(row, attributes))
}

/** Selecting an existing element in the same soul swaps its slot. */
export function changeSoul(row: readonly string[], slot: number, name: string) {
  const next = [...row]
  const previous = next.indexOf(name)
  if (previous >= 0) next[previous] = next[slot]!
  next[slot] = name
  return next
}

export function previewDomain({ base_field, attributes }: Wudao, souls: readonly string[][]) {
  const modifiers = new Map<string, number>()
  const domains = new Map<string, number>()
  for (const [primary, ...secondary] of souls) {
    if (primary) domains.set(primary, (domains.get(primary) ?? 0) + 1)
    for (const name of secondary) modifiers.set(name, (modifiers.get(name) ?? 0) + 1)
  }
  const field = { ...base_field }
  for (const attribute of attributes) {
    const count = modifiers.get(attribute.name) ?? 0
    for (const [key] of parameters) field[key] += (attribute.modifier[key] ?? 0) * count
  }
  return { field, domains: [...domains].sort((left, right) => right[1] - left[1]) }
}
