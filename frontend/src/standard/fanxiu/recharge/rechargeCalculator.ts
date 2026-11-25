export interface Pack {
  name: string
  price: number | null
  pulls: number | null
  limit: number | null
  purchased: number | null
}

export interface Round {
  id: number
  target_pulls: number | null
  free_pulls: number | null
  packs: Pack[]
}

interface CandidatePack extends Omit<Pack, 'pulls'> {
  pulls: number
  round_idx: number
  unit_price: number
}

interface StrategyItem extends CandidatePack {
  status: 'safe' | 'cautious'
  recommendation: string
  cumulative_pulls: number
  cumulative_cost: number
}

export interface StrategyResult {
  packs: StrategyItem[]
  cost: number
  total_pulls: number
  surplus: number
  message?: string
}

export interface RechargeState {
  version: 1
  active_tab: string
  rounds: Round[]
}

const MAX_PULL_DECIMALS = 3
export const RECHARGE_STORAGE_KEY = 'codeyun_fanxiu_recharge_v1'

const DEFAULT_PACKS: Pack[] = [
  { name: '6元包', price: 6, pulls: 2, limit: 1, purchased: 0 },
  { name: '18元包', price: 18, pulls: 4, limit: 1, purchased: 0 },
  { name: '30元包', price: 30, pulls: 5, limit: 1, purchased: 0 },
  { name: '68元包', price: 68, pulls: 10, limit: 1, purchased: 0 },
  { name: '98元包', price: 98, pulls: 14, limit: 1, purchased: 0 },
  { name: '128元包', price: 128, pulls: 16, limit: 1, purchased: 0 },
  { name: '328元包', price: 328, pulls: 35, limit: 3, purchased: 0 },
]

const DAHUA_ZHUANZHUANLE_PACKS: Pack[] = [
  { name: '6元包', price: 6, pulls: 2, limit: 1, purchased: 0 },
  { name: '18元包', price: 18, pulls: 4, limit: 1, purchased: 0 },
  { name: '30元包', price: 30, pulls: 6, limit: 2, purchased: 0 },
  { name: '68元包', price: 68, pulls: 10, limit: 3, purchased: 0 },
  { name: '98元包', price: 98, pulls: 15, limit: 3, purchased: 0 },
  { name: '198元包', price: 198, pulls: 22.5, limit: 3, purchased: 0 },
  { name: '328元包', price: 328, pulls: 30, limit: 5, purchased: 0 },
  { name: '648元包', price: 648, pulls: 50, limit: 0, purchased: 0 },
]

export const PRESETS = [
  { name: '2026春节', packs: DEFAULT_PACKS },
  { name: '2026/3/30 大话转转乐', packs: DAHUA_ZHUANZHUANLE_PACKS },
]

const clonePacks = (packs: Pack[]) => packs.map(pack => ({ ...pack }))
const normalizePullValue = (value: number) => Number(Number(value || 0).toFixed(MAX_PULL_DECIMALS))
const isUnlimitedLimit = (limit: number | null) => Number(limit || 0) <= 0
export const formatPulls = (value: number) => String(normalizePullValue(value))

function normalizeNonNegativeNumber(value: unknown, fallback: number) {
  const normalized = Number(value)
  return Number.isFinite(normalized) && normalized >= 0 ? normalized : fallback
}

export function defaultRechargeRound(): Round {
  return { id: 1, target_pulls: 70, free_pulls: 31, packs: clonePacks(DEFAULT_PACKS) }
}

export function nextRechargeRound(rounds: Round[]): Round {
  const previous = rounds[rounds.length - 1]
  return {
    id: rounds.length + 1,
    target_pulls: previous ? previous.target_pulls : 70,
    free_pulls: previous ? previous.free_pulls : 0,
    packs: (previous?.packs ?? DEFAULT_PACKS).map(pack => ({ ...pack, purchased: 0 })),
  }
}

function normalizePack(value: unknown): Pack {
  const raw = value && typeof value === 'object' ? value as Partial<Pack> : {}
  const limit = Math.floor(normalizeNonNegativeNumber(raw.limit, 1))
  const purchased = Math.floor(normalizeNonNegativeNumber(raw.purchased, 0))
  return {
    name: typeof raw.name === 'string' && raw.name.trim() ? raw.name.trim() : '新礼包',
    price: normalizeNonNegativeNumber(raw.price, 0),
    pulls: normalizePullValue(normalizeNonNegativeNumber(raw.pulls, 0)),
    limit,
    purchased: limit > 0 ? Math.min(purchased, limit) : purchased,
  }
}

function normalizeRound(value: unknown, index: number): Round {
  const raw = value && typeof value === 'object' ? value as Partial<Round> : {}
  return {
    id: index + 1,
    target_pulls: normalizePullValue(normalizeNonNegativeNumber(raw.target_pulls, 70)),
    free_pulls: normalizePullValue(normalizeNonNegativeNumber(raw.free_pulls, index === 0 ? 31 : 0)),
    packs: Array.isArray(raw.packs) && raw.packs.length > 0 ? raw.packs.map(normalizePack) : clonePacks(DEFAULT_PACKS),
  }
}

function normalizeActiveTab(activeTab: unknown, count: number) {
  const parsed = typeof activeTab === 'string' ? Number.parseInt(activeTab, 10) : NaN
  return Number.isFinite(parsed) ? String(Math.min(Math.max(parsed, 0), Math.max(0, count - 1))) : '0'
}

export function loadRechargeState(): RechargeState {
  try {
    const raw = window.localStorage.getItem(RECHARGE_STORAGE_KEY)
    if (raw) {
      const stored = JSON.parse(raw) as Partial<RechargeState> | null
      const rounds = Array.isArray(stored?.rounds) && stored.rounds.length
        ? stored.rounds.map(normalizeRound)
        : [defaultRechargeRound()]
      return { version: 1, active_tab: normalizeActiveTab(stored?.active_tab, rounds.length), rounds }
    }
  } catch {
    // Invalid or inaccessible browser preferences use the initial round.
  }
  return { version: 1, active_tab: '0', rounds: [defaultRechargeRound()] }
}

export function persistRechargeState({ active_tab, rounds }: RechargeState) {
  const normalizedRounds = rounds.map(normalizeRound)
  window.localStorage.setItem(RECHARGE_STORAGE_KEY, JSON.stringify({
    version: 1,
    active_tab: normalizeActiveTab(active_tab, normalizedRounds.length),
    rounds: normalizedRounds,
  }))
}

function getPackPresetSignature(packs: Pack[]) {
  return JSON.stringify(packs.map(pack => ({
    name: pack.name,
    price: normalizeNonNegativeNumber(pack.price, 0),
    pulls: normalizePullValue(normalizeNonNegativeNumber(pack.pulls, 0)),
    limit: Math.floor(normalizeNonNegativeNumber(pack.limit, 1)),
  })))
}

const presetNames = new Map(PRESETS.map(preset => [getPackPresetSignature(preset.packs), preset.name]))

export function getRoundPresetName(round: Round) {
  return presetNames.get(getPackPresetSignature(round.packs)) ?? '自定义'
}

export function getRechargeTotals(rounds: Round[]) {
  let target = 0
  let pulls = 0
  let spent = 0
  for (const round of rounds) {
    target += Number(round.target_pulls || 0)
    pulls += Number(round.free_pulls || 0)
    for (const pack of round.packs) {
      pulls += Number(pack.pulls || 0) * Number(pack.purchased || 0)
      spent += Number(pack.price || 0) * Number(pack.purchased || 0)
    }
  }
  return { target: normalizePullValue(target), pulls: normalizePullValue(pulls), spent }
}

export function formatPackFullPurchaseSummary(packs: Pack[], packIndex: number) {
  let totalPulls = 0
  let totalCost = 0
  for (let index = 0; index <= packIndex; index++) {
    const pack = packs[index]
    const pulls = Number(pack.pulls || 0)
    const price = Number(pack.price || 0)
    if (isUnlimitedLimit(pack.limit)) {
      if (pulls > 0 || price > 0) {
        return `${pulls > 0 ? '∞' : formatPulls(totalPulls)}抽 / ${price > 0 ? '∞' : Number(totalCost.toFixed(2))}元`
      }
      continue
    }
    const copies = Math.floor(normalizeNonNegativeNumber(pack.limit, 0))
    totalPulls += pulls * copies
    totalCost += price * copies
  }
  return `${formatPulls(totalPulls)}抽 / ${Number(totalCost.toFixed(2))}元`
}

function getExpandableCopies(pack: CandidatePack, neededPulls: number, maxPackPulls: number) {
  if (pack.pulls <= 0) return 0
  if (isUnlimitedLimit(pack.limit)) {
    return Math.max(0, Math.ceil((neededPulls + maxPackPulls) / pack.pulls))
  }
  return Math.max(0, Math.floor(Number(pack.limit || 0) - Number(pack.purchased || 0)))
}

function solveKnapsack(targetPulls: number, availablePacks: CandidatePack[]) {
  const totalAvailablePulls = normalizePullValue(availablePacks.reduce((sum, pack) => sum + pack.pulls, 0))
  if (totalAvailablePulls < targetPulls) {
    return { selected: [...availablePacks], cost: availablePacks.reduce((sum, pack) => sum + Number(pack.price), 0), pulls: totalAvailablePulls }
  }

  const scaleFactor = 10 ** [targetPulls, ...availablePacks.map(pack => pack.pulls)].reduce((max, value) => {
    const decimals = formatPulls(value).split('.')[1]?.length ?? 0
    return Math.max(max, decimals)
  }, 0)
  const scalePull = (value: number) => Math.round(normalizePullValue(value) * scaleFactor)
  const scaledTargetPulls = scalePull(targetPulls)
  const scaledPulls = availablePacks.map(pack => scalePull(pack.pulls))
  const limitPulls = scaledTargetPulls + Math.max(...scaledPulls, 0) + 1

  const costs = new Array<number>(limitPulls).fill(Infinity)
  const prevWeight = new Array<number>(limitPulls).fill(-1)
  const prevItem = new Array<number>(limitPulls).fill(-1)
  costs[0] = 0

  for (let index = 0; index < availablePacks.length; index++) {
    const price = Number(availablePacks[index].price)
    const pulls = scaledPulls[index]
    if (pulls <= 0) continue

    for (let weight = limitPulls - 1; weight >= pulls; weight--) {
      const cost = costs[weight - pulls] + price
      if (cost < costs[weight]) {
        costs[weight] = cost
        prevWeight[weight] = weight - pulls
        prevItem[weight] = index
      }
    }
  }

  let bestCost = Infinity
  let bestPulls = -1
  for (let weight = scaledTargetPulls; weight < limitPulls; weight++) {
    if (costs[weight] < bestCost) {
      bestCost = costs[weight]
      bestPulls = weight
    }
  }

  const selected: CandidatePack[] = []
  for (let weight = bestPulls; weight > 0 && prevItem[weight] !== -1; weight = prevWeight[weight]) {
    selected.push(availablePacks[prevItem[weight]])
  }
  return { selected, cost: bestCost, pulls: bestPulls === -1 ? 0 : normalizePullValue(bestPulls / scaleFactor) }
}

export function calculateStrategy(rounds: Round[]): StrategyResult {
  const totals = getRechargeTotals(rounds)
  const neededPulls = normalizePullValue(totals.target - totals.pulls)
  if (neededPulls <= 0) {
    return { packs: [], cost: 0, total_pulls: 0, surplus: 0, message: '已达成目标，无需继续购买！' }
  }

  const candidates = rounds.flatMap(round => round.packs.map(pack => ({
    ...pack,
    pulls: Number(pack.pulls || 0),
    round_idx: round.id,
    unit_price: Number(pack.pulls) > 0 ? Number(pack.price) / Number(pack.pulls) : Infinity,
  })))
  const maxPackPulls = Math.max(...candidates.map(pack => pack.pulls), 0)
  const availablePacks: CandidatePack[] = []
  for (const pack of candidates) {
    const copies = getExpandableCopies(pack, neededPulls, maxPackPulls)
    for (let copy = 0; copy < copies; copy++) availablePacks.push(pack)
  }

  const { selected, cost, pulls } = solveKnapsack(neededPulls, availablePacks)
  selected.sort((a, b) => a.round_idx - b.round_idx || a.unit_price - b.unit_price || Number(a.price) - Number(b.price))
  const maxRound = Math.max(...selected.map(pack => pack.round_idx), 0)
  let cumulativePulls = 0
  let cumulativeCost = 0
  const packs = selected.map((pack): StrategyItem => {
    cumulativePulls = normalizePullValue(cumulativePulls + pack.pulls)
    cumulativeCost += Number(pack.price)
    const cautious = Number(pack.price) > 100 && pack.round_idx === maxRound
    return {
      ...pack,
      status: cautious ? 'cautious' : 'safe',
      recommendation: cautious ? '最后补位' : '建议购买',
      cumulative_pulls: cumulativePulls,
      cumulative_cost: cumulativeCost,
    }
  })
  return { packs, cost, total_pulls: pulls, surplus: normalizePullValue(pulls - neededPulls) }
}
