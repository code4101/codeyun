import venueRules from '../../../../../backend/core/paper_research/data/venue-ranks.json' with { type: 'json' }

/** Shared display policy for paper titles, inline citations and bibliography entries.
 * Venue colour follows the current CCF catalogue: A red, B purple, C green.
 * Missing or unranked venues stay neutral. Age only changes lightness.
 */
export interface VenueLike { name: string; workshop?: boolean }
interface MetricsLike { venue?: VenueLike | null }
export type PaperGroup = 'a' | 'b' | 'c' | 'unknown'

interface VenueRule { group: Exclude<PaperGroup, 'unknown'>; label: string; pattern: RegExp }

/** CCF 2026 catalogue. Rules cover the AI catalogue plus adjacent venues used by agent and web research.
 * Findings, workshops, demos and companion tracks do not inherit the main-conference rank. */
const RULES: VenueRule[] = venueRules.rules.map(rule => ({
  group: rule.group as VenueRule['group'], label: rule.label, pattern: new RegExp(rule.pattern, 'i'),
}))
const EXCLUSIONS = venueRules.exclusions.map(pattern => new RegExp(pattern, 'i'))
const rankCache = new Map<string, VenueRule | null>()

function matchVenue(v?: VenueLike | null): VenueRule | null {
  if (!v || v.workshop) return null
  const name = v.name.trim().replace(/\s+/g, ' ')
  if (!name || EXCLUSIONS.some(pattern => pattern.test(name))) return null
  const key = name.toLowerCase()
  if (rankCache.has(key)) return rankCache.get(key) ?? null
  // The cache is bounded because paper libraries may accumulate many one-off publication names.
  if (rankCache.size >= 512) rankCache.clear()
  const rule = RULES.find(({ pattern }) => pattern.test(name)) ?? null
  rankCache.set(key, rule)
  return rule
}

export function venueRank(v?: VenueLike | null): PaperGroup {
  return matchVenue(v)?.group ?? 'unknown'
}

/** Kept for the existing “顶会” badge: only a CCF A venue qualifies. */
export function topVenue(v?: VenueLike | null): string | null {
  const rule = matchVenue(v)
  return rule?.group === 'a' ? rule.label : null
}

const PALETTE: Record<PaperGroup, [number[], number[]]> = {
  a: [[153, 27, 27], [176, 73, 73]],
  b: [[126, 34, 206], [137, 95, 168]],
  c: [[21, 101, 52], [62, 125, 82]],
  unknown: [[55, 65, 81], [101, 109, 120]],
}

export function paperAppearance(metrics?: MetricsLike | null, venue?: VenueLike | string | null,
  year?: number | string | null, now = new Date().getFullYear()) {
  const v = typeof venue === 'string'
    ? (metrics?.venue ?? (venue.trim() ? { name: venue } : null))
    : venue ?? metrics?.venue
  const group = v ? venueRank(v) : 'unknown'
  const match = String(year ?? '').match(/^(\d{4})(?:$|[-/])/)
  const published = match && Number(match[1]) >= 1800 ? Number(match[1]) : null
  const age = published === null ? 0 : Math.max(0, now - published)
  const t = Math.min(age / 12, 1)
  const [dark, light] = PALETTE[group]
  const color = `rgb(${dark.map((v, i) => Math.round(v + (light[i]! - v) * t)).join(', ')})`
  return {
    group,
    color,
    title: v ? `${v.name}${published === null ? '' : ` · ${published} 年`}` : '发表信息未确认',
    style: { color },
    year: published,
  }
}
