export const HERBAL_BATH_HERB_COUNT = 3
export const HERBAL_BATH_DAYS = 10
export const HERBAL_BATH_HERB_TIERS = [1, 2, 3, 4, 5] as const
export type HerbalBathHerbTier = (typeof HERBAL_BATH_HERB_TIERS)[number]

export interface HerbalBathRealm {
  id: string
  name: string
  rank: number
  requirement: number
  intakePool: number
}

export interface HerbalBathRow extends HerbalBathRealm {
  gains: Record<HerbalBathHerbTier, number>
  baselineFloor: number
}

const MONTHLY_DRAW_RATE = 0.15
const MEDITATION_MULTIPLIER = 2

// 默认基准：难度倍率 ×1，功法、心境、悟性、洞府等参考收益倍率均取 1。
export const HERBAL_BATH_REALMS: readonly Omit<HerbalBathRealm, 'intakePool'>[] = [
  { id: '炼气', name: '炼气', rank: 1, requirement: 365 },
  { id: '筑基', name: '筑基', rank: 2, requirement: 2600 },
  { id: '金丹', name: '金丹', rank: 3, requirement: 10000 },
  { id: '元婴', name: '元婴', rank: 4, requirement: 32000 },
  { id: '化神', name: '化神', rank: 5, requirement: 100000 },
  { id: '炼虚', name: '炼虚', rank: 6, requirement: 300000 },
  { id: '合体', name: '合体', rank: 7, requirement: 900000 },
  { id: '大乘', name: '大乘', rank: 8, requirement: 2700000 },
]

const INTAKE_POOLS: Record<string, number> = {
  炼气: 500,
  筑基: 1100,
  金丹: 1700,
  元婴: 2500,
  化神: 3700,
}

function intakePoolOf(realmRank: number): number {
  for (let rank = realmRank; rank >= 1; rank -= 1) {
    const realm = HERBAL_BATH_REALMS.find(each => each.rank === rank)
    const pool = realm ? INTAKE_POOLS[realm.id] : undefined
    if (pool !== undefined) return pool
  }
  return 3700
}

export function herbalBathPotency(herbTier: number, realmRank: number): { numerator: number; denominator: number } {
  if (herbTier >= realmRank) return { numerator: 1, denominator: 1 }
  if (herbTier === realmRank - 1) return { numerator: 1, denominator: 4 }
  return { numerator: 0, denominator: 1 }
}

export function herbalBathBaselineFloor(intakePool: number): number {
  const reference = Math.max(
    1,
    Math.round(intakePool * MONTHLY_DRAW_RATE * HERBAL_BATH_DAYS / 30),
  )
  return Math.ceil(reference * MEDITATION_MULTIPLIER)
}

export function herbalBathGain(
  requirement: number,
  realmRank: number,
  herbTier: HerbalBathHerbTier,
  intakePool: number,
): number {
  const potency = herbalBathPotency(herbTier, realmRank)
  if (potency.numerator === 0) return 0
  const base = Math.trunc(
    requirement * herbTier * HERBAL_BATH_HERB_COUNT * potency.numerator
    / (100 * potency.denominator),
  )
  return Math.max(base, herbalBathBaselineFloor(intakePool))
}

export const HERBAL_BATH_ROWS: readonly HerbalBathRow[] = HERBAL_BATH_REALMS.map(realm => {
  const intakePool = intakePoolOf(realm.rank)
  const gains = Object.fromEntries(HERBAL_BATH_HERB_TIERS.map(tier => [
    tier,
    herbalBathGain(realm.requirement, realm.rank, tier, intakePool),
  ])) as Record<HerbalBathHerbTier, number>
  return {
    ...realm,
    intakePool,
    gains,
    baselineFloor: herbalBathBaselineFloor(intakePool),
  }
})
