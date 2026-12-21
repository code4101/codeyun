import type { SubtitleStage } from './subtitleStage'
import type { Segment } from './transcriptParagraphs'

export interface VideoStudy {
  title: string
  duration: number
  media_url: string
  source_url: string
  subtitle_source: string
  subtitle_status: string
  subtitle_stage: SubtitleStage
  subtitle_revision?: string
  segments: Segment[]
  playback_needs_preparation?: boolean
}

export interface Keyframe {
  id: string
  time: number
  subtitle: string
  sentence_start: number | null
  note: string
  image_url: string
}

export const isLocalStudy = (id: string) => id.startsWith('local-') || id.startsWith('titan-')
export const studyEndpoint = (id: string) => `/video-study/${encodeURIComponent(id)}`

export function videoStudyError(error: unknown, fallback: string) {
  const detail = (error as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}
