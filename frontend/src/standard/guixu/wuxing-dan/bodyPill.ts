import {
  PILL_QUALITY_OPTIONS,
  PILL_TIER_OPTIONS,
  type WuxingDanPillTier,
  type WuxingDanQuality,
} from './wuxingDan'

export interface BodyPillRow {
  tier: WuxingDanPillTier
  label: string
  name: string
  baseGain: number
  craftDays: number
  gains: Record<WuxingDanQuality, number>
}

const BODY_PILL_DEFINITIONS: ReadonlyArray<{
  tier: 2 | 3 | 4 | 5
  name: string
  baseGain: number
}> = [
  { tier: 2, name: '锻骨丹', baseGain: 260 },
  { tier: 3, name: '淬髓丹', baseGain: 1000 },
  { tier: 4, name: '铸身丹', baseGain: 3200 },
  { tier: 5, name: '太虚锻体丹', baseGain: 10000 },
]

function craftDaysOf(tier: WuxingDanPillTier): number {
  const option = PILL_TIER_OPTIONS.find(each => each.tier === tier)
  if (!option) throw new Error(`missing pill tier option: ${tier}`)
  return option.craftDays
}

function fixedEffectFactor(baseGain: number, factor: number): number {
  // 与游戏一致：正数按四舍五入（.5 远离零取整）。
  return Math.floor(baseGain * factor + 0.5)
}

export const BODY_PILL_ROWS: readonly BodyPillRow[] = BODY_PILL_DEFINITIONS.map(definition => {
  const gains = Object.fromEntries(PILL_QUALITY_OPTIONS.map(quality => [
    quality.quality,
    fixedEffectFactor(definition.baseGain, quality.effectFactor),
  ])) as Record<WuxingDanQuality, number>
  return {
    tier: definition.tier,
    label: PILL_TIER_OPTIONS[definition.tier - 1].label,
    name: definition.name,
    baseGain: definition.baseGain,
    craftDays: craftDaysOf(definition.tier),
    gains,
  }
})
