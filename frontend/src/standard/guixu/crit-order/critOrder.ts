/**
 * 暴击词条顺序
 *
 * 初始暴击率 0%、暴击伤害 200%（普通伤害 100%）。
 * 每次词条二选一，按最高值：暴击率 +8 个百分点，或暴击伤害 +30 个百分点。
 * 期望伤害倍率 = 1 + 暴击率 ×（暴击伤害 − 100%）。
 * 每一步取边际提升更大的一项，得到的前缀就是该次数下的最优分配。
 */
export const BASE_CRIT_RATE = 0
export const BASE_CRIT_DAMAGE = 200
export const CRIT_RATE_STEP = 8
export const CRIT_DAMAGE_STEP = 30

export type CritChoice = 'rate' | 'damage'

export interface CritStep {
  index: number
  choice: CritChoice
  critRate: number
  critDamage: number
  /** 期望伤害倍率，普通命中为 1。 */
  expected: number
  /** 这一步带来的期望伤害倍率增量。 */
  gain: number
}

export function expectedDamage(critRate: number, critDamage: number): number {
  return 1 + (critRate / 100) * (critDamage / 100 - 1)
}

export function buildCritSteps(count: number): CritStep[] {
  const steps: CritStep[] = []
  let critRate = BASE_CRIT_RATE
  let critDamage = BASE_CRIT_DAMAGE
  let expected = expectedDamage(critRate, critDamage)
  for (let index = 1; index <= count; index += 1) {
    const rateGain = (CRIT_RATE_STEP / 100) * (critDamage / 100 - 1)
    const damageGain = (critRate / 100) * (CRIT_DAMAGE_STEP / 100)
    const choice: CritChoice = rateGain >= damageGain ? 'rate' : 'damage'
    if (choice === 'rate') critRate += CRIT_RATE_STEP
    else critDamage += CRIT_DAMAGE_STEP
    const next = expectedDamage(critRate, critDamage)
    steps.push({ index, choice, critRate, critDamage, expected: next, gain: next - expected })
    expected = next
  }
  return steps
}
