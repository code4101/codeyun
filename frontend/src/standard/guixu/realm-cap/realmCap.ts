/**
 * 归墟行境界层数上限
 *
 * 内容表每个可修炼境界的面板阶段都是 10 层（凡俗 0 层），
 * 十层以上为超阶段：需求逐层 ×2（overStageFactor: 2.0），
 * 玩家冥想可继续累积（overStage: true），没有固定上限。
 * 实际封顶来自 int32 溢出：需求 ≥ 2,147,483,647 即返回 int.MaxValue，无法再升层。
 */
export const THRESHOLD_STAGE = 10
export const BASE_STAGES = 10
export const INT_MAX = 2147483647

export interface RealmCapSeed {
  id: string
  name: string
  unit: string
  /** 第 10 层所需修为（未乘灵根与 NPC 系数）。 */
  lastStageRequirement: number
}

export interface RealmCapRow extends RealmCapSeed {
  /** 单灵根玩家（倍率 1.0）能升到的最高层数。 */
  capStage: number
  /** 封顶层的需求，仍小于 int32 上限。 */
  capRequirement: number
  /** 封顶层之上再翻倍的需求，已溢出。 */
  overflowRequirement: number
}

export const REALM_CAP_SEEDS: RealmCapSeed[] = [
  { id: '炼气', name: '炼气', unit: '层', lastStageRequirement: 365 },
  { id: '筑基', name: '筑基', unit: '台', lastStageRequirement: 2600 },
  { id: '金丹', name: '金丹', unit: '转', lastStageRequirement: 10000 },
  { id: '元婴', name: '元婴', unit: '变', lastStageRequirement: 32000 },
  { id: '化神', name: '化神', unit: '重', lastStageRequirement: 100000 },
  { id: '炼虚', name: '炼虚', unit: '劫', lastStageRequirement: 300000 },
  { id: '合体', name: '合体', unit: '印', lastStageRequirement: 900000 },
  { id: '大乘', name: '大乘', unit: '果', lastStageRequirement: 2700000 },
]

function buildRow(seed: RealmCapSeed): RealmCapRow {
  let stage = THRESHOLD_STAGE
  let requirement = seed.lastStageRequirement
  for (;;) {
    const next = requirement * 2
    if (next >= INT_MAX) {
      return {
        ...seed,
        capStage: stage,
        capRequirement: requirement,
        overflowRequirement: next,
      }
    }
    stage += 1
    requirement = next
  }
}

export const REALM_CAP_ROWS: RealmCapRow[] = REALM_CAP_SEEDS.map(buildRow)

/** 按万、亿缩写；不足一千保留整数。 */
export function formatAmount(value: number): string {
  if (value >= 100_000_000) return `${trimZero((value / 100_000_000).toFixed(2))}亿`
  if (value >= 1_000) return `${trimZero((value / 10_000).toFixed(2))}万`
  return value.toLocaleString('en-US')
}

function trimZero(text: string): string {
  return text.replace(/\.?0+$/, '')
}
