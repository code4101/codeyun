export type WuxingDanSource = 'buy' | 'craft'
export type WuxingDanQuality = 1 | 2 | 3 | 4
export type WuxingDanPillTier = 1 | 2 | 3 | 4 | 5

/** 由「来源 × 品阶 × 品质」推导出的单炉参数。 */
export interface WuxingDanParameters {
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
  source: WuxingDanSource
  pillTier: WuxingDanPillTier
  quality: WuxingDanQuality
}

export interface WuxingDanConfig {
  /** 已有悟性，100 表示基准读书速度，167 表示 167%。 */
  baseWuxing: number
  /** 累计减工期百分比（多级/多来源先相加），0 表示不减。 */
  craftDaysReductionPct: number
  /** 当前比较的方案列表，可增删改。 */
  scenarios: WuxingDanScenario[]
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

/** 游戏里的减工期按 5% 一档增减。 */
export const CRAFT_DAYS_REDUCTION_STEP = 5
export const MAX_CRAFT_DAYS_REDUCTION_PCT = 100

/** 已有悟性的合理取值范围，同时也是滑块范围。 */
export const MIN_BASE_WUXING = 50
export const MAX_BASE_WUXING = 300

/**
 * 悟性丹 1～5 品数据：
 * - 工期取工坊 daysByTier（炼丹 daysScale = 1）：1/2/5/12/30 天；
 * - 产量取炼丹炉 FurnaceYield（按五品造诣、五品丹炉）：6/6/6/5/3 颗；
 * - 效果取 effect.minor_insight 等，每品持续 30/45/60/75/90 天，基础额外增速 8/15/25/30/35%。
 */
export const PILL_TIER_OPTIONS: ReadonlyArray<{
  tier: WuxingDanPillTier
  label: string
  effectDays: number
  baseBonusPct: number
  craftDays: number
  yieldPerCraft: number
}> = [
  { tier: 1, label: '一品', effectDays: 30, baseBonusPct: 8, craftDays: 1, yieldPerCraft: 6 },
  { tier: 2, label: '二品', effectDays: 45, baseBonusPct: 15, craftDays: 2, yieldPerCraft: 6 },
  { tier: 3, label: '三品', effectDays: 60, baseBonusPct: 25, craftDays: 5, yieldPerCraft: 6 },
  { tier: 4, label: '四品', effectDays: 75, baseBonusPct: 30, craftDays: 12, yieldPerCraft: 5 },
  { tier: 5, label: '五品', effectDays: 90, baseBonusPct: 35, craftDays: 30, yieldPerCraft: 3 },
]

/** 品质只放大额外增速（timed_modifier 的 AmountPct）；四舍五入 .5 远离零，持续时间不变。 */
export const PILL_QUALITY_OPTIONS: ReadonlyArray<{
  quality: WuxingDanQuality
  label: string
  effectFactor: number
}> = [
  { quality: 1, label: '下阶', effectFactor: 0.8 },
  { quality: 2, label: '中阶', effectFactor: 1 },
  { quality: 3, label: '上阶', effectFactor: 1.3 },
  { quality: 4, label: '顶阶', effectFactor: 1.6 },
]

export function normalizeBaseWuxing(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_CONFIG.baseWuxing
  return Math.min(MAX_BASE_WUXING, Math.max(MIN_BASE_WUXING, value))
}

export function normalizeCraftDaysReductionPct(value: number): number {
  if (!Number.isFinite(value)) return 0
  const clamped = Math.min(MAX_CRAFT_DAYS_REDUCTION_PCT, Math.max(0, value))
  return Math.round(clamped / CRAFT_DAYS_REDUCTION_STEP) * CRAFT_DAYS_REDUCTION_STEP
}

/** 工具数据结构版本。改动默认值或字段时 +1，旧缓存的 v0/r 会保留并为旧方案迁移组合。 */
export const TOOL_VERSION = 5
export const STORAGE_KEY = 'guixu:wuxing-dan'

function roundAwayFromZero(value: number): number {
  return value < 0 ? -Math.round(-value) : Math.round(value)
}

export function scenarioParameters(scenario: Pick<WuxingDanScenario, 'source' | 'pillTier' | 'quality'>): WuxingDanParameters {
  const tier = PILL_TIER_OPTIONS[scenario.pillTier - 1]
  const quality = PILL_QUALITY_OPTIONS[scenario.quality - 1]
  return {
    craftDays: scenario.source === 'craft' ? tier.craftDays : 0,
    // 购买视为可无限连续购买，单颗直接接上下一颗，所以 n=1、t=0。
    yieldPerCraft: scenario.source === 'craft' ? tier.yieldPerCraft : 1,
    effectDays: tier.effectDays,
    bonusPct: roundAwayFromZero(tier.baseBonusPct * quality.effectFactor),
  }
}

export function scenarioLabel(source: WuxingDanSource, pillTier: WuxingDanPillTier, quality: WuxingDanQuality): string {
  const sourceName = source === 'buy' ? '买' : '自炼'
  return `${sourceName}${PILL_TIER_OPTIONS[pillTier - 1].label}${PILL_QUALITY_OPTIONS[quality - 1].label}`
}

function scenarioBaseId(source: WuxingDanSource, pillTier: WuxingDanPillTier, quality: WuxingDanQuality): string {
  const qualityId = ['low', 'mid', 'high', 'top'][quality - 1]
  return `${source}-${pillTier}-${qualityId}`
}

const SCENARIOS: WuxingDanScenario[] = [
  { id: 'buy-2-mid', label: '买二品中阶', source: 'buy', pillTier: 2, quality: 2 },
  { id: 'buy-3-mid', label: '买三品中阶', source: 'buy', pillTier: 3, quality: 2 },
  { id: 'craft-3-top', label: '自炼三品顶阶', source: 'craft', pillTier: 3, quality: 4 },
  { id: 'craft-4-mid', label: '自炼四品中阶', source: 'craft', pillTier: 4, quality: 2 },
  { id: 'craft-4-upper', label: '自炼四品上阶', source: 'craft', pillTier: 4, quality: 3 },
  { id: 'craft-4-top', label: '自炼四品顶阶', source: 'craft', pillTier: 4, quality: 4 },
]

export const DEFAULT_CONFIG: WuxingDanConfig = {
  baseWuxing: 100,
  craftDaysReductionPct: 0,
  scenarios: SCENARIOS,
}

function cloneDefaultScenarios(): WuxingDanScenario[] {
  return SCENARIOS.map(scenario => ({ ...scenario }))
}

export function defaultConfig(): WuxingDanConfig {
  return {
    baseWuxing: DEFAULT_CONFIG.baseWuxing,
    craftDaysReductionPct: DEFAULT_CONFIG.craftDaysReductionPct,
    scenarios: cloneDefaultScenarios(),
  }
}

/** 按来源、品阶、品质创建方案；id 已被占用时追加序号。 */
export function createScenario(
  source: WuxingDanSource,
  pillTier: WuxingDanPillTier,
  quality: WuxingDanQuality,
  existing: WuxingDanScenario[],
): WuxingDanScenario {
  const baseId = scenarioBaseId(source, pillTier, quality)
  const ids = new Set(existing.map(scenario => scenario.id))
  let id = baseId
  let suffix = 2
  while (ids.has(id)) {
    id = `${baseId}-${suffix}`
    suffix += 1
  }
  return {
    id,
    label: scenarioLabel(source, pillTier, quality),
    source,
    pillTier,
    quality,
  }
}

function finiteNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function nonNegativeNumber(value: unknown): number | null {
  const number = finiteNumber(value)
  return number === null ? null : Math.max(0, number)
}

function isSource(value: unknown): value is WuxingDanSource {
  return value === 'buy' || value === 'craft'
}

function isPillTier(value: unknown): value is WuxingDanPillTier {
  return value === 1 || value === 2 || value === 3 || value === 4 || value === 5
}

function isQuality(value: unknown): value is WuxingDanQuality {
  return value === 1 || value === 2 || value === 3 || value === 4
}

function readScenario(value: unknown): WuxingDanScenario | null {
  if (!value || typeof value !== 'object') return null
  const record = value as Record<string, unknown>
  if (typeof record.id !== 'string' || record.id === '') return null
  if (typeof record.label !== 'string') return null
  if (!isSource(record.source) || !isPillTier(record.pillTier) || !isQuality(record.quality)) return null
  return {
    id: record.id,
    label: record.label,
    source: record.source,
    pillTier: record.pillTier,
    quality: record.quality,
  }
}

const LEGACY_SPEC_BY_ID: Record<string, Pick<WuxingDanScenario, 'source' | 'pillTier' | 'quality'>> = {
  'buy-2-mid': { source: 'buy', pillTier: 2, quality: 2 },
  'buy-3-mid': { source: 'buy', pillTier: 3, quality: 2 },
  'craft-3-top': { source: 'craft', pillTier: 3, quality: 4 },
  'craft-4-mid': { source: 'craft', pillTier: 4, quality: 2 },
  'craft-4-upper': { source: 'craft', pillTier: 4, quality: 3 },
  'craft-4-top': { source: 'craft', pillTier: 4, quality: 4 },
}

function specForLegacyParameters(parameters: WuxingDanParameters) {
  for (const source of ['buy', 'craft'] as const) {
    for (const tier of PILL_TIER_OPTIONS) {
      for (const quality of PILL_QUALITY_OPTIONS) {
        const derived = scenarioParameters({ source, pillTier: tier.tier, quality: quality.quality })
        if (
          derived.craftDays === parameters.craftDays
          && derived.yieldPerCraft === parameters.yieldPerCraft
          && derived.effectDays === parameters.effectDays
          && derived.bonusPct === parameters.bonusPct
        ) {
          return { source, pillTier: tier.tier, quality: quality.quality }
        }
      }
    }
  }
  return null
}

/** v2～v4 的方案存的是自由数值；按已知 id 或参数反查迁移成来源/品阶/品质组合。 */
function readLegacyScenario(value: unknown): WuxingDanScenario | null {
  if (!value || typeof value !== 'object') return null
  const record = value as Record<string, unknown>
  if (typeof record.id !== 'string' || record.id === '') return null
  if (typeof record.label !== 'string') return null
  if (!record.tier || typeof record.tier !== 'object') return null
  const tier = record.tier as Record<string, unknown>
  const craftDays = nonNegativeNumber(tier.craftDays)
  const yieldPerCraft = nonNegativeNumber(tier.yieldPerCraft)
  const effectDays = nonNegativeNumber(tier.effectDays)
  const bonusPct = nonNegativeNumber(tier.bonusPct)
  if (craftDays === null || yieldPerCraft === null || effectDays === null || bonusPct === null) return null
  const spec = LEGACY_SPEC_BY_ID[record.id]
    ?? specForLegacyParameters({ craftDays, yieldPerCraft, effectDays, bonusPct })
  if (!spec) return null
  return {
    id: record.id,
    label: record.label,
    ...spec,
  }
}

function readScenarios(value: unknown, legacy: boolean): WuxingDanScenario[] {
  if (!Array.isArray(value)) return cloneDefaultScenarios()
  if (value.length === 0) return []
  const seen = new Set<string>()
  const scenarios: WuxingDanScenario[] = []
  for (const item of value) {
    const scenario = legacy ? readLegacyScenario(item) : readScenario(item)
    if (!scenario || seen.has(scenario.id)) continue
    seen.add(scenario.id)
    scenarios.push(scenario)
  }
  return scenarios.length > 0 ? scenarios : cloneDefaultScenarios()
}

function readConfig(value: unknown, legacyScenarios: boolean): WuxingDanConfig | null {
  if (!value || typeof value !== 'object') return null
  const record = value as Record<string, unknown>
  const baseWuxing = finiteNumber(record.baseWuxing)
  if (baseWuxing === null) return null
  return {
    baseWuxing: normalizeBaseWuxing(baseWuxing),
    craftDaysReductionPct: normalizeCraftDaysReductionPct(
      finiteNumber(record.craftDaysReductionPct) ?? 0,
    ),
    scenarios: readScenarios(record.scenarios, legacyScenarios),
  }
}

/** 读取本浏览器缓存；没有缓存或版本过旧时保留可解析的 v0/r，旧方案迁移成组合。 */
export function loadConfig(): WuxingDanConfig {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return defaultConfig()
    const stored = JSON.parse(raw) as { version?: unknown; config?: unknown }
    if (stored.version !== TOOL_VERSION && stored.version !== 2 && stored.version !== 3 && stored.version !== 4) {
      return defaultConfig()
    }
    return readConfig(stored.config, stored.version !== TOOL_VERSION) ?? defaultConfig()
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
  tier: WuxingDanParameters,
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
  const tierResult = computeTier(baseWuxing, scenarioParameters(scenario), craftDaysReductionPct)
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
    const tier = scenarioParameters(scenario)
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
