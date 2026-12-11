/**
 * 聚宝盆合成收益模型
 *
 * 盆子放两件同品同 ID 物品，过一个月结算，产出同品类高一品的随机一件。
 * 储物类每品正好三种，且同品同价，所以合出哪种都不影响期望收益。
 * 目标五品从 s 品起步：底料 n = 2^(T-s) 件，合成 m = n-1 次。
 * 一个完整周期受两件事同时限制：
 *   - 盆子每月只合一次：m / 盆子数 个月；
 *   - 自炼每月只有 D 个生产日：n * 单件天数 / D 个月（连续排产，不向上取整）。
 * 周期取两者较大值，净收益和时间都按周期摊到每个月。
 *
 * 灵石基准是盆子的机会成本：一个盆子月用来合成，就少了这个月放灵石的收益。
 * 链本身的毛利与灵石基准无关；境界只决定盆子能放入的最高品级。
 */
export const REALMS = [
  { id: 'fan', name: '凡俗', rank: 0 },
  { id: 'lianqi', name: '炼气', rank: 1 },
  { id: 'zhuji', name: '筑基', rank: 2 },
  { id: 'jindan', name: '金丹', rank: 3 },
  { id: 'yuanying', name: '元婴', rank: 4 },
  { id: 'huashen', name: '化神', rank: 5 },
  { id: 'lianxu', name: '炼虚', rank: 6 },
  { id: 'heti', name: '合体', rank: 7 },
  { id: 'dacheng', name: '大乘', rank: 8 },
] as const

export type Realm = (typeof REALMS)[number]
export type RealmId = Realm['id']

export const DIFFICULTIES = [
  { id: 'real', name: '真实', sellPct: 50 },
  { id: 'challenge', name: '挑战', sellPct: 70 },
  { id: 'normal', name: '普通', sellPct: 70 },
  { id: 'casual', name: '休闲', sellPct: 90 },
] as const

export type Difficulty = (typeof DIFFICULTIES)[number]
export type DifficultyId = Difficulty['id']

/**
 * 每个盆子每月放灵石的基准收益，取自 content/models/economy_model.json
 * 的 basinStonesByRealm：凡俗/炼气 70、筑基 120、金丹 200、元婴 300、化神 500。
 * 化神以上没有单独配置，游戏代码 BasinStonesOf 回退到最高档 500。
 */
export const REALM_BASIN_BASE: Record<RealmId, number> = {
  fan: 70,
  lianqi: 70,
  zhuji: 120,
  jindan: 200,
  yuanying: 300,
  huashen: 500,
  lianxu: 500,
  heti: 500,
  dacheng: 500,
}

/** 放入灵石后跨过月界结算，返还为投入的两倍。 */
export const BASIN_STONE_MULTIPLIER = 2

/** 灵石参考表：同值境界合并；化神是配置值、炼虚起是兜底，语义不同，不合并。 */
export const BASIN_STONE_ROWS = (() => {
  const rows: { realm: string; deposit: number; fallback: boolean }[] = []
  for (const realm of REALMS) {
    const deposit = REALM_BASIN_BASE[realm.id]
    const fallback = realm.rank >= 6
    const last = rows[rows.length - 1]
    if (last && last.deposit === deposit && last.fallback === fallback) last.realm += `、${realm.name}`
    else rows.push({ realm: realm.name, deposit, fallback })
  }
  return rows
})()

export const TIER_LABELS = ['一品', '二品', '三品', '四品', '五品'] as const
export const TIER_COLORS = ['#c25b6b', '#d99a2b', '#2aa889', '#4f7cff', '#8a63d2'] as const

export interface RealmCeiling {
  /** 盆子按境界规则可放入的最高品级（化神以上为五品）。 */
  feedCap: number
  /** 实际有用的最高入盆品级；五品没有六品产物，所以封顶四品。 */
  input: number
  /** 最高产出品级；凡俗为 0。 */
  output: number
}

/**
 * 聚宝盆的入盆上限由境界决定：只能放不高于当前境界的品级，产出再高一品。
 * 五品没有六品产物，所以化神以上虽然能放五品，实用链仍是四品→五品。
 */
export function realmCeiling(realm: Realm): RealmCeiling {
  const feedCap = Math.max(0, realm.rank)
  const input = Math.min(feedCap, 4)
  const output = input > 0 ? Math.min(5, input + 1) : 0
  return { feedCap, input, output }
}

export interface TierParams {
  /** 物品基础价值（灵石）。 */
  value: number
  /** 单件炼制天数。 */
  craftDays: number
  /** 主料单价。 */
  mainPrice: number
  /** 辅料单价。 */
  fillerPrice: number
}

export interface JubaopenEconConfig {
  realm: RealmId
  /** 自己能炼到的最高品级（受炼器等级限制，通常等于境界）。 */
  craftCap: number
  /** 目标产出品级，2–5。 */
  targetTier: number
  difficulty: DifficultyId
  /** 未鉴定时售价减半。 */
  appraised: boolean
  /** 每个盆子每月放灵石的收益，用于计算机会成本。 */
  basinBase: number
  source: 'craft' | 'buy'
  /** 全主料，或固定 3 件主料 + 其余辅料。 */
  materialMode: 'full' | 'mixed'
  /** 每炉投料件数，6–12；只影响材料成本。 */
  pieces: number
  /** 直接购入底料时的价格系数。 */
  buyFactor: number
  /** 同时使用的盆子格数；每格独立结算，每月各合一次。 */
  basinCount: number
  /** 每月可用于炼器的生产日，默认 30。 */
  prodDaysPerMonth: number
  tiers: TierParams[]
}

export interface JubaopenEconRow {
  key: string
  startTier: number
  targetTier: number
  direct: boolean
  baseItems: number
  merges: number
  cost: number
  craftDays: number
  craftMonths: number
  mergeMonths: number
  cycleMonths: number
  craftDaysPerMonth: number
  requiredCraftDaysPerMonth: number
  revenue: number
  netPerItem: number
  netPerMonth: number
  netOverBasin: number
  feasible: boolean
  bottleneck: 'craft' | 'basin' | 'balanced' | 'none'
  infeasibleReason?: string
}

const DEFAULT_TIERS: TierParams[] = [
  { value: 20, craftDays: 2, mainPrice: 3, fillerPrice: 3 },
  { value: 100, craftDays: 4, mainPrice: 10, fillerPrice: 10 },
  { value: 499, craftDays: 10, mainPrice: 60, fillerPrice: 30 },
  { value: 2494, craftDays: 24, mainPrice: 500, fillerPrice: 100 },
  { value: 12468, craftDays: 60, mainPrice: 1500, fillerPrice: 1500 },
]

export const TOOL_VERSION = 1
export const STORAGE_KEY = 'guixu:jubaopen-econ'

export function defaultConfig(): JubaopenEconConfig {
  return {
    realm: 'yuanying',
    craftCap: 4,
    targetTier: 5,
    difficulty: 'real',
    appraised: true,
    basinBase: REALM_BASIN_BASE.yuanying,
    source: 'craft',
    materialMode: 'full',
    pieces: 6,
    buyFactor: 1,
    basinCount: 1,
    prodDaysPerMonth: 30,
    tiers: DEFAULT_TIERS.map(tier => ({ ...tier })),
  }
}

function finiteOr(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

function readTier(value: unknown, fallback: TierParams): TierParams {
  if (!value || typeof value !== 'object') return { ...fallback }
  const record = value as Record<string, unknown>
  return {
    value: Math.max(0, finiteOr(record.value, fallback.value)),
    craftDays: Math.max(0, finiteOr(record.craftDays, fallback.craftDays)),
    mainPrice: Math.max(0, finiteOr(record.mainPrice, fallback.mainPrice)),
    fillerPrice: Math.max(0, finiteOr(record.fillerPrice, fallback.fillerPrice)),
  }
}

/** 容忍缺字段：能读的读，读不到的用默认值，避免升级后整份配置作废。 */
function readConfig(value: unknown): JubaopenEconConfig | null {
  if (!value || typeof value !== 'object') return null
  const base = defaultConfig()
  const record = value as Record<string, unknown>
  const realm = REALMS.some(item => item.id === record.realm) ? record.realm as RealmId : base.realm
  const difficulty = DIFFICULTIES.some(item => item.id === record.difficulty)
    ? record.difficulty as DifficultyId
    : base.difficulty
  const rawTiers = Array.isArray(record.tiers) ? record.tiers : null
  const tiers = rawTiers
    ? base.tiers.map((fallback, index) => readTier(rawTiers[index], fallback))
    : base.tiers
  return {
    realm,
    craftCap: clamp(Math.round(finiteOr(record.craftCap, base.craftCap)), 1, 5),
    targetTier: clamp(Math.round(finiteOr(record.targetTier, base.targetTier)), 1, 5),
    difficulty,
    appraised: typeof record.appraised === 'boolean' ? record.appraised : base.appraised,
    basinBase: clamp(finiteOr(record.basinBase, REALM_BASIN_BASE[realm]), 0, 10000),
    source: record.source === 'buy' ? 'buy' : 'craft',
    materialMode: record.materialMode === 'mixed' ? 'mixed' : 'full',
    pieces: clamp(Math.round(finiteOr(record.pieces, base.pieces)), 6, 12),
    buyFactor: clamp(finiteOr(record.buyFactor, base.buyFactor), 0.5, 1.5),
    basinCount: clamp(Math.round(finiteOr(record.basinCount, base.basinCount)), 1, 11),
    prodDaysPerMonth: clamp(Math.round(finiteOr(record.prodDaysPerMonth, base.prodDaysPerMonth)), 10, 30),
    tiers,
  }
}

export function loadConfig(): JubaopenEconConfig {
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

export function saveConfig(config: JubaopenEconConfig): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: TOOL_VERSION, config }))
  } catch {
    // 浏览器禁用存储时只保留本次会话的修改。
  }
}

export function realmOf(config: JubaopenEconConfig): Realm {
  return REALMS.find(item => item.id === config.realm) ?? REALMS[0]
}

export function difficultyOf(config: JubaopenEconConfig): Difficulty {
  return DIFFICULTIES.find(item => item.id === config.difficulty) ?? DIFFICULTIES[0]
}

/** 盆子能放入的最高品级 = 境界序号；能产出的最高品级再多一品，封顶五品。 */
export function maxTargetTier(config: JubaopenEconConfig): number {
  return realmCeiling(realmOf(config)).output
}

export function effectiveTargetTier(config: JubaopenEconConfig): number {
  return clamp(config.targetTier, 2, Math.max(2, maxTargetTier(config)))
}

export function maxStartTier(config: JubaopenEconConfig): number {
  const realmCap = realmCeiling(realmOf(config)).input
  const craftCap = config.source === 'craft' ? config.craftCap : 5
  return Math.max(0, Math.min(realmCap, craftCap, effectiveTargetTier(config) - 1))
}

/** 实际售价比例：难度比例 × 鉴定。 */
export function effectiveSellRate(config: JubaopenEconConfig): number {
  return (difficultyOf(config).sellPct / 100) * (config.appraised ? 1 : 0.5)
}

function computeRow(
  config: JubaopenEconConfig,
  startTier: number,
  targetTier: number,
  direct: boolean,
): JubaopenEconRow {
  const baseItems = direct ? 1 : 2 ** (targetTier - startTier)
  const merges = direct ? 0 : baseItems - 1
  const tier = config.tiers[startTier - 1]
  const target = config.tiers[targetTier - 1]
  const perCraft = config.materialMode === 'full'
    ? config.pieces * tier.mainPrice
    : Math.min(3, config.pieces) * tier.mainPrice + Math.max(0, config.pieces - 3) * tier.fillerPrice
  const cost = config.source === 'buy' ? baseItems * tier.value * config.buyFactor : baseItems * perCraft
  const craftDays = config.source === 'craft' ? baseItems * tier.craftDays : 0
  const craftMonths = config.source === 'craft' && config.prodDaysPerMonth > 0
    ? craftDays / config.prodDaysPerMonth
    : 0
  const mergeMonths = merges / Math.max(1, config.basinCount)
  const cycleMonths = Math.max(mergeMonths, craftMonths)
  const craftDaysPerMonth = cycleMonths > 0 ? craftDays / cycleMonths : 0
  const requiredCraftDaysPerMonth = config.source === 'craft'
    ? (mergeMonths > 0 ? craftDays / mergeMonths : craftDays)
    : 0
  const revenue = target.value * effectiveSellRate(config)
  const netPerItem = revenue - cost
  const netPerMonth = cycleMonths > 0 ? netPerItem / cycleMonths : 0
  const netOverBasin = cycleMonths > 0
    ? (netPerItem - merges * config.basinBase) / cycleMonths
    : 0
  const feasible = config.source === 'buy' || tier.craftDays <= config.prodDaysPerMonth
  const bottleneck: JubaopenEconRow['bottleneck'] = direct
    ? 'none'
    : merges === 0
      ? 'none'
      : craftMonths > mergeMonths
        ? 'craft'
        : craftMonths < mergeMonths
          ? 'basin'
          : 'balanced'
  return {
    key: direct ? `direct-${targetTier}` : `start-${startTier}`,
    startTier,
    targetTier,
    direct,
    baseItems,
    merges,
    cost,
    craftDays,
    craftMonths,
    mergeMonths,
    cycleMonths,
    craftDaysPerMonth,
    requiredCraftDaysPerMonth,
    revenue,
    netPerItem,
    netPerMonth,
    netOverBasin,
    feasible,
    bottleneck,
    infeasibleReason: feasible ? undefined : `单件炼制 ${tier.craftDays} 天，超过每月 ${config.prodDaysPerMonth} 天`,
  }
}

/**
 * 每种起步品级一行；另加一行“直接炼目标品”作为对照。
 * 购买底料时不存在“直接买目标再卖”的合成链，不加对照行。
 */
export function computeResults(config: JubaopenEconConfig): JubaopenEconRow[] {
  const target = effectiveTargetTier(config)
  const rows: JubaopenEconRow[] = []
  const maxStart = maxStartTier(config)
  for (let startTier = 1; startTier <= maxStart; startTier++) {
    rows.push(computeRow(config, startTier, target, false))
  }
  if (config.source === 'craft' && target <= config.craftCap) {
    rows.push(computeRow(config, target, target, true))
  }
  return rows
}

/** 以“比放灵石多”作为决策指标，而不是毛利；灵石基准是盆子的机会成本。 */
export function bestRow(rows: JubaopenEconRow[]): JubaopenEconRow | null {
  const feasible = rows.filter(row => row.feasible && Number.isFinite(row.netOverBasin))
  if (!feasible.length) return null
  return feasible.reduce((best, row) => row.netOverBasin > best.netOverBasin ? row : best)
}

const COMPARISON_REALM_IDS: RealmId[] = ['lianqi', 'zhuji', 'jindan', 'yuanying', 'huashen']

export interface RealmComparison {
  realm: Realm
  ceiling: RealmCeiling
  targetTier: number
  best: JubaopenEconRow | null
}

/**
 * 按当前参数逐境界重算，用来对比“境界上限”带来的台阶。
 * 灵石基准取各境界默认值，避免把机会成本和入盆上限混在一起。
 */
export function compareRealms(config: JubaopenEconConfig): RealmComparison[] {
  return COMPARISON_REALM_IDS.map(id => {
    const realm = REALMS.find(item => item.id === id) ?? REALMS[1]
    const realmConfig: JubaopenEconConfig = {
      ...config,
      realm: id,
      targetTier: Math.min(5, realm.rank + 1),
      basinBase: REALM_BASIN_BASE[id],
    }
    return {
      realm,
      ceiling: realmCeiling(realm),
      targetTier: effectiveTargetTier(realmConfig),
      best: bestRow(computeResults(realmConfig)),
    }
  })
}

export function formatStones(value: number): string {
  if (!Number.isFinite(value)) return '—'
  return Math.round(value).toLocaleString('zh-CN')
}

/** 月数显示：整数不带小数，否则保留一位。 */
export function formatMonths(value: number): string {
  if (!Number.isFinite(value)) return '—'
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}
