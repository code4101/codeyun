export const LOTTERY_STORAGE_KEY = 'codeyun_fanxiu_lottery_model_v1'
const DEFAULT_GUARANTEE_COUNT = 8
export const MIN_GUARANTEE_COUNT = 2
export const MAX_GUARANTEE_COUNT = 50

export const lotteryPresets = [
  { key: 'late-ramp', label: '软保底' },
  { key: 'uniform', label: '均匀' },
  { key: 'must-pity', label: '纯保底' },
  { key: 'early-ramp', label: '前置' },
] as const

type PresetKey = typeof lotteryPresets[number]['key']

export interface LotterySettings {
  guaranteeCount: number
  targetHitCount: number
  cutPositions: number[]
}

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

export function normalizeGuaranteeCount(value: unknown) {
  const parsed = Math.round(Number(value))
  if (!Number.isFinite(parsed)) return DEFAULT_GUARANTEE_COUNT
  return clamp(parsed, MIN_GUARANTEE_COUNT, MAX_GUARANTEE_COUNT)
}

export function normalizeTargetHitCount(value: unknown) {
  const parsed = Number(value)
  if (!Number.isFinite(parsed)) return 1
  return Math.max(0, parsed)
}

function normalizeProbability(value: unknown) {
  const parsed = Number(value)
  if (!Number.isFinite(parsed)) return 0
  return clamp(parsed, 0, 1)
}

export function roundProbability(value: number) {
  return Math.round(normalizeProbability(value) * 10000) / 10000
}

function sortedCuts(values: unknown[]) {
  return values.map(normalizeProbability).sort((a, b) => a - b)
}

function uniformCuts(count: number) {
  return Array.from({ length: count - 1 }, (_, index) => roundProbability((index + 1) / count))
}

function weightedCuts(count: number, getWeight: (draw: number, count: number) => number) {
  const weights = Array.from({ length: count }, (_, index) => Math.max(0, getWeight(index + 1, count)))
  const total = weights.reduce((sum, weight) => sum + weight, 0) || 1
  let cumulative = 0
  return weights.slice(0, -1).map(weight => {
    cumulative += weight / total
    return roundProbability(cumulative)
  })
}

export function presetCuts(key: PresetKey, count: number) {
  if (key === 'must-pity') return Array.from({ length: count - 1 }, () => 0)
  if (key === 'uniform') return uniformCuts(count)
  if (key === 'early-ramp') return weightedCuts(count, (draw, total) => total - draw + 1)
  return weightedCuts(count, draw => draw)
}

function softSegment(start: number, end: number, steps: number) {
  if (steps <= 0) return []
  const distance = end - start
  const totalWeight = (steps * (steps + 1)) / 2
  let cumulativeWeight = 0
  return Array.from({ length: steps }, (_, index) => {
    cumulativeWeight += index + 1
    return roundProbability(start + distance * (cumulativeWeight / totalWeight))
  })
}

export function anchoredCuts(count: number, draw: number, percent: number | undefined) {
  const anchorDraw = clamp(Math.round(draw), 1, count - 1)
  const anchorValue = roundProbability((percent ?? 0) / 100)
  const before = softSegment(0, anchorValue, anchorDraw)
  const after = softSegment(anchorValue, 1, count - anchorDraw)
  return [...before, ...after].slice(0, count - 1)
}

export function fitCutCount(count: number, cuts: unknown[]) {
  const needed = count - 1
  const current = sortedCuts(cuts).slice(0, needed)
  const fallback = uniformCuts(count)
  while (current.length < needed) current.push(fallback[current.length] ?? 0)
  return current.map(roundProbability)
}

function defaultLotterySettings(): LotterySettings {
  return {
    guaranteeCount: DEFAULT_GUARANTEE_COUNT,
    targetHitCount: 1,
    cutPositions: presetCuts('late-ramp', DEFAULT_GUARANTEE_COUNT),
  }
}

export function loadLotterySettings(storage: Pick<Storage, 'getItem'>): LotterySettings {
  try {
    const raw = storage.getItem(LOTTERY_STORAGE_KEY)
    if (!raw) return defaultLotterySettings()
    const saved = JSON.parse(raw) as Partial<LotterySettings>
    const guaranteeCount = normalizeGuaranteeCount(saved.guaranteeCount)
    return {
      guaranteeCount,
      targetHitCount: normalizeTargetHitCount(saved.targetHitCount),
      cutPositions: sortedCuts(fitCutCount(guaranteeCount, Array.isArray(saved.cutPositions) ? saved.cutPositions : [])),
    }
  } catch {
    return defaultLotterySettings()
  }
}

export function calculateLottery({ guaranteeCount, targetHitCount, cutPositions }: LotterySettings) {
  const cuts = sortedCuts(cutPositions)
  let previous = 0
  const rows = [...cuts, 1].map((cumulative, index) => {
    const row = { draw: index + 1, cumulative, exact: Math.max(0, cumulative - previous), rangeStart: previous }
    previous = cumulative
    return row
  })
  const expectedDraws = rows.reduce((sum, row) => sum + row.draw * row.exact, 0)
  return {
    cuts,
    rows,
    expectedDraws,
    expectedSavedDraws: guaranteeCount - expectedDraws,
    hitRatePerDraw: expectedDraws > 0 ? 1 / expectedDraws : 0,
    expectedTotalDraws: expectedDraws * targetHitCount,
  }
}

export function formatNumber(value: number, digits = 2) {
  return value.toFixed(digits).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
}

export function formatPercent(value: number) {
  return `${formatNumber(normalizeProbability(value) * 100, 2)}%`
}
