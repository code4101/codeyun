import type { FanxiuMagicTreasureHallSnapshot, FanxiuMagicTreasureItem } from '@/api/fanxiu/inventory'

const routineAttributes = [
  '攻击', '灵力', '气血', '气血上限', '守御', '灵力恢复', '功法增伤', '功法减伤',
  '攻击加成', '灵力加成', '气血加成', '攻击资质', '灵力资质', '气血资质',
].join('|')
const amount = String.raw`(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:万|亿)?%?`
const routineUpgrade = new RegExp(String.raw`^(?:${routineAttributes})\s*\+\s*${amount}$`)
const routinePermanent = new RegExp(String.raw`^角色永久增加(?:攻击|灵力|气血|气血上限)加成\s*${amount}$`)

export function listTreasures(snapshot: FanxiuMagicTreasureHallSnapshot) {
  return [...snapshot.fabao, ...snapshot.xiantiangubao, ...snapshot.houtiangubao].sort((left, right) =>
    Number(right.owned) - Number(left.owned)
    || Number(right.catalog_quality ?? right.quality ?? 0) - Number(left.catalog_quality ?? left.quality ?? 0)
    || Number(right.rank || 0) - Number(left.rank || 0)
    || Number(right.wujing_level || 0) - Number(left.wujing_level || 0)
    || left.name.localeCompare(right.name, 'zh-CN'))
}

export function filterTreasures(treasures: FanxiuMagicTreasureItem[], search: string) {
  const query = search.trim().toLocaleLowerCase()
  if (!query) return treasures
  return treasures.filter(item => [item.name, item.type, item.original_effect, item.shenlian_effect]
    .some(value => String(value || '').toLocaleLowerCase().includes(query)))
}

export function visibleUpgradeEffects(item: FanxiuMagicTreasureItem) {
  return item.upgrade_effects.filter(effect => {
    const text = String(effect.description || '').trim()
    return Math.abs(effect.stage - item.rank) <= 5 || !(routineUpgrade.test(text) || routinePermanent.test(text))
  })
}

export function qualityColor(item: FanxiuMagicTreasureItem) {
  const hex = String(item.catalog_quality_color || '').replace(/^#/, '')
  return /^[0-9a-f]{6}$/i.test(hex) ? `#${hex}` : 'var(--el-text-color-regular, #606266)'
}
