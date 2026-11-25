import type { DeviceImageRecord } from '@/api/deviceFiles'

const clipDuration = 5 * 60
const clipStep = clipDuration - 5
const stableAge = 10 * 60 * 1000
const temporarySuffixes = ['.crdownload', '.download', '.part', '.tmp', '.aria2', '.!qb', '.!ut', '.td', '.downloading']

export interface CourseMediaItem {
  id: string
  name: string
  kind?: string
  duration?: number | null
  size?: number | null
  modifiedAt?: number | null
  sourceRecord?: DeviceImageRecord
}

export interface CourseClip {
  item: CourseMediaItem
  start: number
  end: number
}

export function toCourseMediaItem(record: DeviceImageRecord): CourseMediaItem {
  return {
    id: String(record.id), name: record.name, kind: record.kind,
    duration: typeof record.duration_ms === 'number' ? record.duration_ms / 1000 : null,
    size: record.size, modifiedAt: record.modified_at, sourceRecord: record,
  }
}

function eligible(item: CourseMediaItem, now: number): item is CourseMediaItem & { duration: number } {
  if (item.kind !== 'video' || typeof item.duration !== 'number' || !Number.isFinite(item.duration) || item.duration <= 0) return false
  const name = item.name.toLowerCase()
  if (temporarySuffixes.some(suffix => name.endsWith(suffix))) return false
  const size = item.size ?? item.sourceRecord?.size
  if (typeof size === 'number' && Number.isFinite(size) && size <= 0) return false
  const modified = item.modifiedAt ?? item.sourceRecord?.modified_at
  return typeof modified !== 'number' || !Number.isFinite(modified) || now - modified >= stableAge
}

function shuffle<T>(items: T[], random: () => number) {
  const result = [...items]
  for (let index = result.length - 1; index > 0; index--) {
    const swap = Math.floor(random() * (index + 1))
    ;[result[index], result[swap]] = [result[swap]!, result[index]!]
  }
  return result
}

/** Choose one window per video. A long video has the same selection weight as a short one. */
export function chooseClipAttempts(
  items: readonly CourseMediaItem[],
  recent: readonly string[],
  random = Math.random,
  now = Date.now(),
): CourseClip[] {
  const videos = items.filter(item => eligible(item, now))
  const historyLimit = Math.min(20, Math.max(0, videos.length - 1))
  const excluded = new Set(historyLimit > 0 ? recent.slice(-historyLimit) : [])
  const fresh = videos.filter(item => !excluded.has(item.id))
  const repeated = videos.filter(item => excluded.has(item.id))
  return [...shuffle(fresh, random), ...shuffle(repeated, random)].slice(0, 16).map(item => {
    const duration = item.duration!
    const count = Math.max(1, Math.ceil((duration - clipDuration) / clipStep) + 1)
    const start = Math.floor(random() * count) * clipStep
    return { item, start, end: Math.min(duration, start + clipDuration) }
  })
}

export function rememberClip(recent: readonly string[], clip: CourseClip) {
  return [...recent.filter(id => id !== clip.item.id), clip.item.id].slice(-80)
}

function formatClock(seconds: number) {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const end = String(total % 60).padStart(2, '0')
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${end}` : `${minutes}:${end}`
}

export function formatClipRange({ start, end }: CourseClip) {
  return `${formatClock(start)}-${formatClock(end)}`
}
