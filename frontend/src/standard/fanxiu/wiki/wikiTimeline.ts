import type { FanxiuTimelineHint } from '@/api/fanxiu/catalogCommon'

type TimelineCarrier = {
  time_hints?: FanxiuTimelineHint[];
  schedule_time_hints?: unknown[];
  first_time_hint?: FanxiuTimelineHint | null;
} | null | undefined

function decodeScheduleTimeHint(value: unknown): FanxiuTimelineHint | null {
  if (!Array.isArray(value)) return null
  const [source, label, date, time, kind, confidence, timeCode, evidence] = value
  return {
    source: String(source || ''),
    label: String(label || ''),
    date: String(date || ''),
    time: String(time || ''),
    kind: String(kind || ''),
    confidence: String(confidence || ''),
    time_code: String(timeCode || ''),
    evidence: String(evidence || ''),
  }
}

export function getTimelineHints(item: TimelineCarrier) {
  const hints = item?.time_hints?.filter(Boolean) ?? []
  if (hints.length) return hints
  const scheduleHints = item?.schedule_time_hints
    ?.map(decodeScheduleTimeHint)
    .filter((hint): hint is FanxiuTimelineHint => Boolean(hint)) ?? []
  if (scheduleHints.length) return scheduleHints
  return item?.first_time_hint ? [item.first_time_hint] : []
}

export function getFirstTimelineHint(item: TimelineCarrier) {
  return item?.first_time_hint ?? getTimelineHints(item)[0] ?? null
}

export function getTimelineValueHints(item: TimelineCarrier) {
  const hints = getTimelineHints(item)
  const values: FanxiuTimelineHint[] = []
  const seen = new Set<string>()
  for (const hint of hints) {
    const key = [hint.date || '', hint.time || '', hint.time_code || ''].join('|')
    if (key === '||' || seen.has(key)) continue
    seen.add(key)
    values.push(hint)
  }
  return values.length ? values : hints
}

function getTimelineDateText(hint: FanxiuTimelineHint | null | undefined) {
  if (!hint) return ''
  if (hint.date && hint.time) return `${hint.date} ${hint.time}`
  if (hint.date) return hint.date
  if (hint.time_code) return `相对时程 ${hint.time_code}`
  return ''
}

function getTimelineHintName(hint: FanxiuTimelineHint | null | undefined) {
  if (!hint) return ''
  return String(hint.activity_name || hint.activity_little_name || hint.activity_id || '').trim()
}

export function getTimelineHintLabel(hint: FanxiuTimelineHint) {
  const mergedCount = Number(hint.merged_count || 0)
  return [
    getTimelineDateText(hint),
    getTimelineHintName(hint),
    hint.label,
    mergedCount > 1 ? `${mergedCount}条证据` : '',
    hint.via_item_name ? `由 ${hint.via_item_name} 关联` : '',
  ].filter(Boolean).join(' · ')
}

export function getTimelineHintTitle(hint: FanxiuTimelineHint) {
  return [
    hint.sources?.length ? `来源 ${hint.sources.join('、')}` : hint.source,
    hint.activity_ids?.length ? `活动ID ${hint.activity_ids.join('、')}` : '',
    hint.evidences?.length ? `证据 ${hint.evidences.join('、')}` : hint.evidence,
    hint.confidence ? `置信度 ${hint.confidence}` : '',
  ].filter(Boolean).join(' / ')
}

export function getFirstTimelineLabel(item: TimelineCarrier) {
  const hint = getFirstTimelineHint(item)
  const text = getTimelineDateText(hint)
  return text ? `最早线索 ${text}` : ''
}

export function getFirstTimelineShortLabel(item: TimelineCarrier) {
  const hint = getFirstTimelineHint(item)
  return hint?.date || ''
}
