export type SpeedMode = 'linear' | 'compound'

export interface QijiSettings {
  jiangshenTokenCount: number | null
  baseAttack: number | null
  speedPercent: number | null
  speedMode: SpeedMode
  topCount: number | null
  capIncrement: number | null
  incrementText: string
}

export const STORAGE_KEY = 'codeyun_fanxiu_qiji_zhumo_v1'
const LEGACY_STORAGE_KEY = 'codeyun_fanxiu_stat_optimizer_v1'
export const CRIT_POINT_COST = 10
const TOKENS_PER_POINT = 5

const defaultIncrements = [
  8, 9, 9, 10, 11, 12, 13, 14, 15, 16, 17, 19, 20, 22, 24, 26, 28,
  30, 32, 35, 38, 41, 44, 47, 51, 55, 60, 64, 70, 70, 70, 70, 70, 70,
]

export const DEFAULT_SETTINGS = {
  jiangshenTokenCount: 235,
  baseAttack: 100,
  speedPercent: 10,
  speedMode: 'linear',
  topCount: 10,
  capIncrement: 70,
  incrementText: defaultIncrements.join(', '),
} satisfies QijiSettings

function normalizeNumber(value: unknown, fallback: number, min = 0, max = 1_000_000) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? Math.min(max, Math.max(min, parsed)) : fallback
}

function normalizeInteger(value: unknown, fallback: number, min = 0, max = 10_000) {
  return Math.round(normalizeNumber(value, fallback, min, max))
}

export function loadQijiSettings() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY) ?? window.localStorage.getItem(LEGACY_STORAGE_KEY)
    if (!raw) return DEFAULT_SETTINGS
    const data = JSON.parse(raw) as Partial<QijiSettings> & { totalPoints?: unknown }
    if (!data || typeof data !== 'object' || Array.isArray(data)) return DEFAULT_SETTINGS
    return {
      jiangshenTokenCount: data.jiangshenTokenCount === undefined
        ? normalizeInteger(data.totalPoints, DEFAULT_SETTINGS.jiangshenTokenCount / TOKENS_PER_POINT) * TOKENS_PER_POINT
        : normalizeInteger(data.jiangshenTokenCount, DEFAULT_SETTINGS.jiangshenTokenCount, 0, 100_000),
      baseAttack: normalizeNumber(data.baseAttack, DEFAULT_SETTINGS.baseAttack),
      speedPercent: normalizeNumber(data.speedPercent, DEFAULT_SETTINGS.speedPercent),
      speedMode: data.speedMode === 'compound' ? 'compound' as const : 'linear' as const,
      topCount: normalizeInteger(data.topCount, DEFAULT_SETTINGS.topCount, 1, 100),
      capIncrement: normalizeNumber(data.capIncrement, DEFAULT_SETTINGS.capIncrement),
      incrementText: typeof data.incrementText === 'string' ? data.incrementText : DEFAULT_SETTINGS.incrementText,
    }
  } catch {
    return DEFAULT_SETTINGS
  }
}

export function formatNumber(value: number, digits = 2) {
  if (!Number.isFinite(value)) return '-'
  if (Number.isInteger(value)) return String(value)
  return value.toFixed(digits).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
}

export function formatMultiplier(value: number) {
  return `${formatNumber(value, 4)}x`
}

export function formatPercent(value: number, digits = 2) {
  return `${formatNumber(value * 100, digits)}%`
}

function parseIncrements(raw: string) {
  const values: number[] = []
  const invalid: string[] = []
  for (const token of raw.split(/[,，\s]+/).filter(Boolean)) {
    const parsed = Number(token)
    if (Number.isFinite(parsed) && parsed >= 0) values.push(parsed)
    else invalid.push(token)
  }
  const error = invalid.length
    ? `无法解析：${invalid.slice(0, 6).join('、')}${invalid.length > 6 ? '...' : ''}`
    : ''
  return { values, error }
}

export function calculateQiji(settings: QijiSettings) {
  const tokenCount = normalizeInteger(settings.jiangshenTokenCount, DEFAULT_SETTINGS.jiangshenTokenCount, 0, 100_000)
  const totalPoints = Math.floor(tokenCount / TOKENS_PER_POINT)
  const tokensLeft = tokenCount % TOKENS_PER_POINT
  const critPoints = Math.min(totalPoints, CRIT_POINT_COST)
  const pointsLeft = totalPoints - critPoints
  const { values: increments, error } = parseIncrements(settings.incrementText)
  const base = { totalPoints, tokensLeft, critPoints, pointsLeft, error, incrementCount: increments.length }

  const initialAttack = normalizeNumber(settings.baseAttack, DEFAULT_SETTINGS.baseAttack)
  const overflowIncrement = normalizeNumber(settings.capIncrement, DEFAULT_SETTINGS.capIncrement)
  const speedGain = normalizeNumber(settings.speedPercent, DEFAULT_SETTINGS.speedPercent, 0, 10_000) / 100
  const count = normalizeInteger(settings.topCount, DEFAULT_SETTINGS.topCount, 1, 100)
  let listedAttack = initialAttack
  // Every candidate extends the previous attack prefix. Overflow uses the same
  // direct multiplication as the original calculation.
  const ranked = error ? [] : Array.from({ length: pointsLeft + 1 }, (_, attackLevels) => {
    if (attackLevels > 0 && attackLevels <= increments.length) listedAttack += increments[attackLevels - 1]!
    const attackValue = listedAttack + Math.max(0, attackLevels - increments.length) * overflowIncrement
    const speedLevels = pointsLeft - attackLevels
    const speedMultiplier = settings.speedMode === 'compound'
      ? (1 + speedGain) ** speedLevels
      : 1 + speedLevels * speedGain
    return { attackLevels, speedLevels, attackValue, speedMultiplier, dps: attackValue * speedMultiplier }
  }).sort((left, right) => right.dps - left.dps)
  const best = ranked[0]
  const top = ranked.slice(0, count).map(row => ({
    ...row,
    relativeDps: best && best.dps > 0 ? row.dps / best.dps : 0,
  }))
  return { ...base, best, top }
}
