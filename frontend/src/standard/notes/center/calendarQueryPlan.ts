import {
  buildScanNoteProgramRequest, createFixedRangeProgram, getEnabledNoteProgramRules, normalizeNoteProgramRule,
  type NoteCalendarSummaryBucketRequest, type NoteCalendarSummaryRequest, type NoteProgramChannel,
  type NoteProgramRequest, type NoteProgramRule,
} from '@/api/noteRepository'
import { NOTE_WEIGHT_MIN } from '@/features/notes/noteWeight'
import type { CalendarScale } from './calendarWeightStyle'

interface VolumeRange {
  id: string
  startTs: number
  endTs: number
}

interface CalendarQueryOptions {
  scale: CalendarScale
  startTs: number
  endTs: number
  year: number
  volumeId: string
  eraVolumes: readonly VolumeRange[]
  limit: number
  data: NoteProgramChannel
  view: NoteProgramChannel
  fixedData: readonly NoteProgramRule[]
  fixedView: NoteProgramChannel
}
type SummaryBucket = NoteCalendarSummaryBucketRequest & { limit: number }
export type CalendarSummaryRequest = Omit<NoteCalendarSummaryRequest, 'buckets'> & { buckets: SummaryBucket[] }

export interface CalendarQueryPlan {
  key: string
  request: NoteProgramRequest
  summary: CalendarSummaryRequest | null
}

const padMonth = (index: number) => String(index + 1).padStart(2, '0')
export const getYearSummaryBucketKey = (year: number, month: number) => `year:${year}:${padMonth(month)}`
export const getVolumeSummaryBucketKey = (volume: string, year: number, month: number) => `volume:${volume}:${year}:${padMonth(month)}`
export const getEraSummaryBucketKey = (volume: string, year: number) => `era:${volume}:${year}`
const isIncludeAll = (rule?: NoteProgramRule) => rule?.action === 'include' && normalizeNoteProgramRule(rule).matcher.kind === 'all'

export function isAllVisibleProgram(program: NoteProgramChannel) {
  const rules = getEnabledNoteProgramRules(program)
  return program.default ? rules.length === 0 : rules.length === 1 && isIncludeAll(rules[0])
}

function summaryPushdown(program: NoteProgramChannel) {
  const rules = getEnabledNoteProgramRules(program).map(rule => normalizeNoteProgramRule(rule))
  if (!program.default && !isIncludeAll(rules.shift())) return null
  return rules.every(rule => {
    const { matcher, action } = rule
    if (matcher.kind !== 'field' || !matcher.field || matcher.op === 'regex_search') return false
    const field = String(matcher.field)
    if (action === 'exclude') return field.startsWith('custom_fields.')
    return action === 'filter' && !['id', 'start_at', 'updated_at'].includes(field)
      && !field.startsWith('custom_fields.') && matcher.op !== 'not_contains'
  }) ? rules : null
}

/** Clamp both scan and summary reads to the same visible period and mandatory source rules. */
export function buildCalendarQueryPlan(options: CalendarQueryOptions): CalendarQueryPlan {
  const { scale, startTs, endTs, data, view, fixedData, fixedView } = options
  const base = createFixedRangeProgram(startTs, endTs - 1, 'start_at')
  const [range] = base.rules
  const enabled = getEnabledNoteProgramRules(data)
  const startsWithAll = isIncludeAll(enabled[0])
  const fixedRules = fixedData.map(rule => normalizeNoteProgramRule(rule))
  const dataRules = summaryPushdown(data)
  const periodRules = dataRules !== null ? [range, ...dataRules] : [
    ...(data.default || startsWithAll ? [range] : []),
    ...(startsWithAll ? enabled.slice(1) : enabled),
    { ...range, action: 'filter' as const },
  ]
  const request = buildScanNoteProgramRequest({ ...base, rules: [...periodRules, ...fixedRules] }, {
    limit: scale === 'era' ? 30000 : scale === 'volume' ? 10000 : 5000,
    include_edges: false, order_by: 'start_at', order_desc: false,
  })
  const fixedViewRules = summaryPushdown(fixedView)
  const viewRules = summaryPushdown(view)
  const summary: CalendarSummaryRequest | null = scale !== 'month' && dataRules && fixedViewRules && viewRules
    && summaryPushdown({ default: true, rules: fixedRules }) && request.program
    ? {
        query: { ...request, program: { ...request.program, select: {
          ...request.program.select,
          rules: [...request.program.select.rules, ...fixedViewRules, ...viewRules],
        } } },
        min_weight: NOTE_WEIGHT_MIN, include_flat_nodes: false, compact: true,
        buckets: buildBuckets(options, scale),
      }
    : null
  // Keep the existing cache keys so daily users keep their warm calendar.
  return { key: JSON.stringify({ scale, request: summary ?? request }), request, summary }
}

function buildBuckets(options: CalendarQueryOptions, scale: Exclude<CalendarScale, 'month'>): SummaryBucket[] {
  const { year, startTs, endTs, volumeId, eraVolumes, limit } = options
  const result: SummaryBucket[] = []
  function add(key: string, from: number, until: number, rangeStart: number, rangeEnd: number) {
    const start = Math.max(from, rangeStart)
    const end = Math.min(until, rangeEnd)
    if (start < end) result.push({ key, start_at: start / 1000, end_at: (end - 1) / 1000, mode: scale, limit })
  }
  const firstYear = new Date(startTs).getFullYear()
  const lastYear = new Date(endTs - 1).getFullYear()
  if (scale === 'year' || scale === 'volume') {
    for (let y = firstYear; y <= lastYear; y += 1) {
      for (let month = 0; month < 12; month += 1) {
        const key = scale === 'year' ? getYearSummaryBucketKey(year, month) : getVolumeSummaryBucketKey(volumeId, y, month)
        add(key, new Date(y, month, 1).getTime(), new Date(y, month + 1, 1).getTime(), startTs, endTs)
      }
    }
  } else {
    for (const volume of eraVolumes) {
      const last = new Date(volume.endTs - 1).getFullYear()
      for (let y = new Date(volume.startTs).getFullYear(); y <= last; y += 1) {
        add(getEraSummaryBucketKey(volume.id, y), new Date(y, 0, 1).getTime(), new Date(y + 1, 0, 1).getTime(), volume.startTs, volume.endTs)
      }
    }
  }
  return result
}
