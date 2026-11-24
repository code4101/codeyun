import type { ZaohuaPastureSolution } from '@/api/zaohua'

const settingsKey = 'zaohua:pasture:solver-v6'
const plansKey = 'zaohua:pasture:saved-plans-v1'
export const realms = [
  { label: '炼气', count: 9 }, { label: '筑基', count: 14 }, { label: '结丹', count: 19 },
  { label: '元婴', count: 24 }, { label: '化神', count: 29 }, { label: '炼虚', count: 34 },
]

export interface PastureConfig {
  plotCount: number
  realm: string
  productionType: 'herb' | 'pool'
  specialCellCount: number
  enabledBonusIds: number[]
}

export interface StrategyRow { grade: string; herbId: number | ''; demand: number }

export interface PastureSettings extends PastureConfig {
  solution: ZaohuaPastureSolution | null
  solutionKey: string
  strategyRows: StrategyRow[]
}

export interface SavedPlan extends PastureConfig {
  id: string
  name: string
  updatedAt: number
  solution: ZaohuaPastureSolution
  strategyRows: StrategyRow[]
}

export function boundedInteger(value: unknown, minimum: number, maximum: number, fallback: number) {
  const number = Number(value)
  return Number.isFinite(number) ? Math.min(maximum, Math.max(minimum, Math.trunc(number))) : fallback
}

export function pastureConfigKey(config: PastureConfig) {
  return JSON.stringify({
    plotCount: config.plotCount,
    productionType: config.productionType,
    specialCellCount: config.specialCellCount,
    enabledBonusIds: [...config.enabledBonusIds].sort((a, b) => a - b),
  })
}

export function relevantBuildings(productionType: PastureConfig['productionType']) {
  return productionType === 'herb' ? [4, 5] : [5]
}

function restoreConfig(old: Partial<PastureConfig>): PastureConfig {
  const plotCount = boundedInteger(Number(old.plotCount) || 9, 1, 60, 9)
  return {
    plotCount,
    realm: String(old.realm || '炼气'),
    productionType: old.productionType === 'pool' ? 'pool' : 'herb',
    specialCellCount: boundedInteger(old.specialCellCount, 0, plotCount, 0),
    enabledBonusIds: Array.isArray(old.enabledBonusIds) ? old.enabledBonusIds.map(Number).filter(Number.isSafeInteger) : [4, 5],
  }
}

function restoreStrategy(rows: unknown): StrategyRow[] {
  if (!Array.isArray(rows)) return []
  return rows.filter(row => row && typeof row === 'object').map(row => ({
    grade: typeof row.grade === 'string' ? row.grade : '',
    herbId: Number(row.herbId) > 0 ? Number(row.herbId) : '',
    demand: boundedInteger(row.demand, 1, 999, 1),
  }))
}

function read(key: string): unknown {
  try { return JSON.parse(localStorage.getItem(key) ?? 'null') } catch { return null }
}

export function loadSettings(): PastureSettings {
  const old = (read(settingsKey) ?? {}) as Partial<PastureSettings>
  const config = restoreConfig(old)
  const key = pastureConfigKey(config)
  const solution = old.solutionKey === key && Array.isArray(old.solution?.cells) ? old.solution : null
  return { ...config, solution, solutionKey: solution ? key : '', strategyRows: restoreStrategy(old.strategyRows) }
}

export function loadPlans(): SavedPlan[] {
  const old = read(plansKey)
  return Array.isArray(old) ? old.filter(plan => plan?.id && typeof plan.name === 'string' && Array.isArray(plan.solution?.cells)).map(plan => ({
    id: String(plan.id), name: plan.name, updatedAt: Number(plan.updatedAt) || 0,
    ...restoreConfig(plan), solution: plan.solution, strategyRows: restoreStrategy(plan.strategyRows),
  })) : []
}

export function writeSettings(settings: PastureSettings) {
  try { localStorage.setItem(settingsKey, JSON.stringify(settings)) } catch { /* Remain usable without storage. */ }
}

export function writePlans(plans: SavedPlan[]) {
  try {
    localStorage.setItem(plansKey, JSON.stringify(plans))
    return true
  } catch { return false }
}
