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

export interface WuxingDanConfig {
  /** 平时悟性，100 表示基准读书速度，167 表示 167%。 */
  baseWuxing: number
  tiers: WuxingDanTier[]
}

export interface WuxingDanTierResult {
  /** 一轮丹药覆盖的天数：产量 × 每颗持续天数。 */
  coverageDays: number
  /** 一轮总耗时：炼制天数 + 覆盖天数。 */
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

/** 工具数据结构版本。改动默认值或字段时 +1，旧缓存会整份作废并回到新默认值。 */
export const TOOL_VERSION = 1
export const STORAGE_KEY = 'guixu:wuxing-dan'

export const DEFAULT_CONFIG: WuxingDanConfig = {
  baseWuxing: 100,
  tiers: [
    { craftDays: 1, yieldPerCraft: 6, effectDays: 30, bonusPct: 13 },
    { craftDays: 2, yieldPerCraft: 6, effectDays: 45, bonusPct: 24 },
    { craftDays: 5, yieldPerCraft: 6, effectDays: 60, bonusPct: 40 },
    { craftDays: 12, yieldPerCraft: 5, effectDays: 75, bonusPct: 56 },
    { craftDays: 30, yieldPerCraft: 3, effectDays: 90, bonusPct: 58 },
  ],
}

export function defaultConfig(): WuxingDanConfig {
  return { baseWuxing: DEFAULT_CONFIG.baseWuxing, tiers: DEFAULT_CONFIG.tiers.map(tier => ({ ...tier })) }
}

function finiteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function readTier(value: unknown): WuxingDanTier | null {
  if (!value || typeof value !== 'object') return null
  const record = value as Record<string, unknown>
  const craftDays = finiteNumber(record.craftDays)
  const yieldPerCraft = finiteNumber(record.yieldPerCraft)
  const effectDays = finiteNumber(record.effectDays)
  const bonusPct = finiteNumber(record.bonusPct)
  if (craftDays === null || yieldPerCraft === null || effectDays === null || bonusPct === null) return null
  return { craftDays, yieldPerCraft, effectDays, bonusPct }
}

function readConfig(value: unknown): WuxingDanConfig | null {
  if (!value || typeof value !== 'object') return null
  const record = value as Record<string, unknown>
  const baseWuxing = finiteNumber(record.baseWuxing)
  if (baseWuxing === null || !Array.isArray(record.tiers) || record.tiers.length !== DEFAULT_CONFIG.tiers.length) return null
  const tiers = record.tiers.map(readTier)
  if (tiers.some(tier => tier === null)) return null
  return { baseWuxing, tiers: tiers as WuxingDanTier[] }
}

/** 读取本浏览器缓存；没有缓存、版本过旧或结构损坏都回到当前默认值。 */
export function loadConfig(): WuxingDanConfig {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return defaultConfig()
    const stored = JSON.parse(raw) as { version?: unknown; config?: unknown }
    if (stored.version !== TOOL_VERSION) return defaultConfig()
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

export function computeTier(baseWuxing: number, tier: WuxingDanTier): WuxingDanTierResult {
  const coverageDays = tier.yieldPerCraft * tier.effectDays
  const cycleDays = coverageDays + tier.craftDays
  const effectiveWuxing = baseWuxing + tier.bonusPct
  const valid = baseWuxing > 0 && cycleDays > 0 && coverageDays >= 0 && tier.craftDays >= 0
  // 炼丹的几天不读书（速度 0），药效期按 v0 + v1 读；整轮平均下来就是 v2。
  const averageWuxing = valid ? coverageDays * effectiveWuxing / cycleDays : null
  return {
    coverageDays,
    cycleDays,
    craftShare: cycleDays > 0 ? tier.craftDays / cycleDays : 0,
    effectiveWuxing,
    averageWuxing,
    gainPoints: averageWuxing === null ? null : averageWuxing - baseWuxing,
  }
}

/**
 * v2 关于 v0 是直线：v2_i(v0) = A_i·v0 + B_i，
 * A_i = n·m/(t+n·m)，B_i = A_i·v1。
 * 所有直线取上包络，就得到 v0 从 0 增大时最优品级的切换区间。
 */
export interface WuxingDanBestRange {
  tierIndex: number
  /** 区间起点（含）。 */
  from: number
  /** 区间终点（不含）；null 表示没有上限。 */
  to: number | null
}

export function bestTierRanges(tiers: WuxingDanTier[]): WuxingDanBestRange[] {
  if (tiers.length === 0) return []
  const lines = tiers.map(tier => {
    const coverage = tier.yieldPerCraft * tier.effectDays
    const cycle = coverage + tier.craftDays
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
    if (previous && previous.tierIndex === best) {
      previous.to = next ?? null
      continue
    }
    if (previous) previous.to = from
    ranges.push({ tierIndex: best, from, to: next ?? null })
  }
  return ranges
}

export function formatNumber(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return '—'
  return value.toFixed(digits).replace(/\.?0+$/, '')
}
