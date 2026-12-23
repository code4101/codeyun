import type { Segment } from '@/standard/video/video-study/transcriptParagraphs'
import type { VideoStudy } from '@/standard/video/video-study/studyVideoTypes'

export const BILI_PANEL_CHANNEL = 'codeyun.bilibili.panel'
export const BILI_PANEL_VERSION = 1

export type BiliPanelMessage =
  | { type: 'ready' }
  | { type: 'request-state' }
  | { type: 'seek'; time: number }
  | { type: 'capture-frame'; requestId: string }

export type BiliHostMessage =
  | { type: 'time'; time: number; paused?: boolean }
  | { type: 'video'; videoId: string }
  | { type: 'state'; videoId: string; time: number; paused?: boolean }
  | { type: 'frame'; requestId: string; time: number; image: string }
  | { type: 'frame-error'; requestId: string; message: string }

export interface PanelParams {
  videoId: string
  hostOrigin: string
}

export function readPanelParams(search: string): PanelParams {
  const params = new URLSearchParams(search)
  return {
    videoId: (params.get('video') || '').trim(),
    hostOrigin: normalizeOrigin(params.get('hostOrigin') || ''),
  }
}

function normalizeOrigin(value: string) {
  try { return new URL(value).origin } catch { return '' }
}

export function isPanelMessage(data: unknown): data is BiliPanelMessage & { channel: string; version: number } {
  if (!data || typeof data !== 'object') return false
  const message = data as Record<string, unknown>
  if (message.channel !== BILI_PANEL_CHANNEL || message.version !== BILI_PANEL_VERSION) return false
  if (message.type === 'ready' || message.type === 'request-state') return true
  if (message.type === 'seek') return typeof message.time === 'number' && Number.isFinite(message.time)
  return message.type === 'capture-frame' && typeof message.requestId === 'string'
    && message.requestId.length > 0 && message.requestId.length <= 80
}

export function isHostMessage(data: unknown): data is BiliHostMessage & { channel: string; version: number } {
  if (!data || typeof data !== 'object') return false
  const message = data as Record<string, unknown>
  if (message.channel !== BILI_PANEL_CHANNEL || message.version !== BILI_PANEL_VERSION) return false
  if (message.type === 'video') return typeof message.videoId === 'string'
  if (message.type === 'time') return typeof message.time === 'number' && Number.isFinite(message.time)
  if (message.type === 'state') {
    return typeof message.videoId === 'string' && typeof message.time === 'number' && Number.isFinite(message.time)
  }
  if (message.type === 'frame') {
    return typeof message.requestId === 'string' && message.requestId.length > 0 && message.requestId.length <= 80
      && typeof message.time === 'number' && Number.isFinite(message.time) && message.time >= 0
      && typeof message.image === 'string' && message.image.startsWith('data:image/jpeg;base64,')
      && message.image.length <= 3_000_000
  }
  if (message.type === 'frame-error') {
    return typeof message.requestId === 'string' && message.requestId.length > 0 && message.requestId.length <= 80
      && typeof message.message === 'string' && message.message.length <= 500
  }
  return false
}

/** Return the foreground sentence at the Bilibili media time. */
export function currentSentenceIndex(segments: readonly Segment[], time: number) {
  let start = 0
  let end = segments.length
  while (start < end) {
    const middle = (start + end) >>> 1
    if (segments[middle]!.start <= time) start = middle + 1
    else end = middle
  }
  const last = segments[start - 1]
  return last && time < last.end ? start - 1 : -1
}

export function studyPollDelay(study: VideoStudy, playing = false) {
  if (study.subtitle_status === 'ready') {
    if (study.subtitle_stage === 'complete') return undefined
    return playing ? 4_000 : 10_000
  }
  return ['pending', 'catalog', 'processing'].includes(study.subtitle_status) ? playing ? 3_000 : 4_000 : undefined
}
