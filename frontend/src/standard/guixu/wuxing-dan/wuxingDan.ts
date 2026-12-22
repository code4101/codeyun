export interface WuxingDanTier {
  /** 炼一炉所需天数。 */
  craftDays: number
  /** 炼一炉产出的丹药颗数。 */
  yieldPerCraft: number
  /** 每颗药持续天数。 */
  effectDays: number
  /** 每颗药额外增加的悟性百分点（直接加在基础悟性上）。 */
  bonusPct: number
}

export interface WuxingDanScenario {
  id: string
  label: string
  tier: WuxingDanTier
}

export interface WuxingDanConfig {
  /** 平时悟性，100 表示基准读书速度，167 表示 167%。 */
  baseWuxing: number
  /** 累计减工期百分比（多级/多来源先相加），0 表示不减。 */
  craftDaysReductionPct: number
}

export interface WuxingDanTierResult {
  /** 一轮丹药覆盖的天数：产量 × 每颗持续天数。 */
  coverageDays: number
  /** 按减工期规则取整后的实际炼制天数。 */
  effectiveCraftDays: number
  /** 一轮总耗时：实际炼制天数 + 覆盖天数。 */
  cycleDays: number
  /** 炼制时间占一轮的比例。 */
  craftShare: number
  /** 药效期间的速度（v0 + v1）。 */
  effectiveWuxing: number
  /** 折算到整轮的平均速度 v2；参数不合法时为 null。 */
  averageWuxing: number | null
  /** v2 比 v0 高出的百分点；参数不合法时为 null。 */
  gainPoints: number | null
}

export interface WuxingDanScenarioResult extends WuxingDanTierResult {
  /** 相比不吃丹节省的时间比例（百分比）；参数不合法时为 null。 */
  daysSavedPct: number | null
  /** 读完原本需要 1000 天的读书量，现在所需天数；参数不合法时为 null。 */
  readingDays: number | null
}

export interface WuxingDanRankedScenario {
  scenarioIndex: number
  scenario: WuxingDanScenario
  result: WuxingDanScenarioResult
}

/** 固定的比较基准：原本需要 1000 天读完的读书量。 */
export const READING_DAYS = 1000

/** 工具数据结构版本。改动默认值或字段时 +1，旧缓存会整份作废并回到新默认值。 */
export const TOOL_VERSION = 3
export const STORAGE_KEY = 'guixu:wuxing-dan'

/**
 * 商店直接购买的丹药不占炼制时间（t=0、n=1），
 * 相当于无限供应、吃完立刻接下一颗，v2 = v0 + v1。
 */
export const SCENARIOS: WuxingDanScenario[] = [
  {
    id: 'buy-2-mid',
    label: '买二品中阶',
    tier: { craftDays: 0, yieldPerCraft: 1, effectDays: 45, bonusPct: 15 },
  },
  {
    id: 'buy-3-mid',
    label: '买三品中阶',
    tier: { craftDays: 0, yieldPerCraft: 1, effectDays: 60, bonusPct: 25 },
  },
  {
    id: 'craft-3-top',
    label: '自炼三品顶阶',
    tier: { craftDays: 5, yieldPerCraft: 6, effectDays: 60, bonusPct: 40 },
  },
  {
    id: 'craft-4-mid',
    label: '自炼四品中阶',
    tier: { craftDays: 12, yieldPerCraft: 5, effectDays: 75, bonusPct: 30 },
  },
  {
    id: 'craft-4-upper',
    label: '自炼四品上阶',
    tier: { craftDays: 12, yieldPerCraft: 5, effectDays: 75, bonusPct: 39 },
  },
  {
    id: 'craft-4-top',
    label: '自炼四品顶阶',
    tier: { craftDays: 12, yieldPerCraft: 5, effectDays: 75, bonusPct: 56 },
  },
]

export const DEFAULT_CONFIG: WuxingDanConfig = {
  baseWuxing: 100,
  craftDaysReductionPct: 0,
}

export function defaultConfig(): WuxingDanConfig {
  return {
    baseWuxing: DEFAULT_CONFIG.baseWuxing,
    craftDaysReductionPct: DEFAULT_CONFIG.craftDaysReductionPct,
  }
}

function finiteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function readConfig(value: unknown): WuxingDanConfig | null {
  if (!value || typeof value !== 'object') return null
  const record = value as Record<string, unknown>
  const baseWuxing = finiteNumber(record.baseWuxing)
  if (baseWuxing === null) return null
  return {
    baseWuxing,
    craftDaysReductionPct: finiteNumber(record.craftDaysReductionPct) ?? 0,
  }
}

/** 读取本浏览器缓存；没有缓存、版本过旧或结构损坏都回到当前默认值。 */
export function loadConfig(): WuxingDanConfig {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return defaultConfig()
    const stored = JSON.parse(raw) as { version?: unknown; config?: unknown }
    // v2 只有 baseWuxing，可沿用其中的悟性值并把减工期视为 0。
    if (stored.version !== TOOL_VERSION && stored.version !== 2) return defaultConfig()
    return readConfig(stored.config) ?? defaultConfig()
  } catch {
    return defaultConfig()
  }
}

export function saveConfig(config: WuxingDanConfig): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: TOOL_VERSION, config }))
  } catch {
    // 浏览器禁用存储时只保留本次会话的修改。
  }
}

/**
 * 对齐游戏 CraftAffinityRules.CraftDaysAfterSaving：
 * 所有减工期来源先相加成 r，再对单次炼制天数取整；
 * 1 天及以下不变，否则四舍五入（.5 远离零进位）且至少留 1 天。
 */
export function effectiveCraftDays(craftDays: number, reductionPct = 0): number {
  if (!Number.isFinite(craftDays) || !Number.isFinite(reductionPct)) return craftDays
  if (craftDays <= 1) return craftDays
  const adjusted = craftDays * (1 + (-reductionPct) / 100)
  const rounded = adjusted < 0 ? -Math.round(-adjusted) : Math.round(adjusted)
  return Math.max(1, rounded)
}

export function computeTier(
  baseWuxing: number,
  tier: WuxingDanTier,
  craftDaysReductionPct = 0,
): WuxingDanTierResult {
  const coverageDays = tier.yieldPerCraft * tier.effectDays
  const effectiveCraftDaysValue = effectiveCraftDays(tier.craftDays, craftDaysReductionPct)
  const cycleDays = coverageDays + effectiveCraftDaysValue
  const effectiveWuxing = baseWuxing + tier.bonusPct
  const valid = baseWuxing > 0 && cycleDays > 0 && coverageDays >= 0 && effectiveCraftDaysValue >= 0
  // 炼丹的几天不读书（速度 0），药效期按 v0 + v1 读；整轮平均下来就是 v2。
  const averageWuxing = valid ? coverageDays * effectiveWuxing / cycleDays : null
  return {
    coverageDays,
    effectiveCraftDays: effectiveCraftDaysValue,
    cycleDays,
    craftShare: cycleDays > 0 ? effectiveCraftDaysValue / cycleDays : 0,
    effectiveWuxing,
    averageWuxing,
    gainPoints: averageWuxing === null ? null : averageWuxing - baseWuxing,
  }
}

export function computeScenario(
  baseWuxing: number,
  scenario: WuxingDanScenario,
  craftDaysReductionPct = 0,
): WuxingDanScenarioResult {
  const tierResult = computeTier(baseWuxing, scenario.tier, craftDaysReductionPct)
  const averageWuxing = tierResult.averageWuxing
  const valid = averageWuxing !== null && averageWuxing > 0 && baseWuxing > 0
  return {
    ...tierResult,
    daysSavedPct: valid ? (1 - baseWuxing / averageWuxing) * 100 : null,
    readingDays: valid ? READING_DAYS * baseWuxing / averageWuxing : null,
  }
}

/** 计算各方案并按读完 1000 天读书量所需天数升序排列（最快在前）。 */
export function rankScenarios(
  baseWuxing: number,
  craftDaysReductionPct = 0,
  scenarios: WuxingDanScenario[] = SCENARIOS,
): WuxingDanRankedScenario[] {
  return scenarios
    .map((scenario, scenarioIndex) => ({
      scenarioIndex,
      scenario,
      result: computeScenario(baseWuxing, scenario, craftDaysReductionPct),
    }))
    .sort((left, right) => {
      const leftDays = left.result.readingDays
      const rightDays = right.result.readingDays
      if (leftDays === null && rightDays === null) return left.scenarioIndex - right.scenarioIndex
      if (leftDays === null) return 1
      if (rightDays === null) return -1
      return leftDays - rightDays || left.scenarioIndex - right.scenarioIndex
    })
}

/**
 * v2 关于 v0 是直线：v2_i(v0) = A_i·v0 + B_i，
 * A_i = n·m/(t+n·m)，B_i = A_i·v1。
 * 所有直线取上包络，就得到 v0 从 0 增大时最快方案的切换区间。
 */
export interface WuxingDanBestRange {
  scenarioIndex: number
  /** 区间起点（含）。 */
  from: number
  /** 区间终点（不含）；null 表示没有上限。 */
  to: number | null
}

export function bestScenarioRanges(
  scenarios: WuxingDanScenario[] = SCENARIOS,
  craftDaysReductionPct = 0,
): WuxingDanBestRange[] {
  if (scenarios.length === 0) return []
  const lines = scenarios.map(scenario => {
    const tier = scenario.tier
    const coverage = tier.yieldPerCraft * tier.effectDays
    const craftDays = effectiveCraftDays(tier.craftDays, craftDaysReductionPct)
    const cycle = coverage + craftDays
    const usable = Number.isFinite(coverage) && Number.isFinite(cycle) && coverage >= 0 && cycle > 0
    const slope = usable ? coverage / cycle : Number.NEGATIVE_INFINITY
    return { slope, intercept: usable ? slope * tier.bonusPct : 0 }
  })

  const cuts = new Set<number>([0])
  for (let i = 0; i < lines.length; i += 1) {
    for (let j = i + 1; j < lines.length; j += 1) {
      const slopeGap = lines[i].slope - lines[j].slope
      if (!Number.isFinite(slopeGap) || Math.abs(slopeGap) < 1e-12) continue
      const crossing = (lines[j].intercept - lines[i].intercept) / slopeGap
      if (Number.isFinite(crossing) && crossing > 0) cuts.add(crossing)
    }
  }

  const points = [...cuts].sort((left, right) => left - right)
  const bestAt = (v0: number) => {
    let best = 0
    for (let index = 1; index < lines.length; index += 1) {
      if (lines[index].slope * v0 + lines[index].intercept > lines[best].slope * v0 + lines[best].intercept + 1e-9) best = index
    }
    return best
  }

  const ranges: WuxingDanBestRange[] = []
  for (let index = 0; index < points.length; index += 1) {
    const from = points[index]
    const next = points[index + 1]
    // 取样点始终 > 0，避免 v0=0 时与无效直线（-∞）相乘得到 NaN。
    const sample = next === undefined ? from * 2 + 1 : (from + next) / 2
    const best = bestAt(sample)
    const previous = ranges[ranges.length - 1]
    if (previous && previous.scenarioIndex === best) {
      previous.to = next ?? null
      continue
    }
    if (previous) previous.to = from
    ranges.push({ scenarioIndex: best, from, to: next ?? null })
  }
  return ranges
}

export function formatNumber(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return '—'
  return value.toFixed(digits).replace(/\.?0+$/, '')
}
