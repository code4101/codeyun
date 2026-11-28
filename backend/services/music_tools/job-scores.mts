import type { JsonBodyProjection } from '../web/forward-python.mts'

export const musicScoreListPath = /^\/api\/music-tools\/jobs\/[^/]+\/scores$/
export const musicScoreDetailPath = /^\/api\/music-tools\/jobs\/[^/]+\/score$/

type ScoreFile = { key: string; filename: string; size: number; modified_at: number }
type ScoreInputs = {
  id: string
  title: string
  version: string
  kind: string
  source_stem: string | null
  tempo_bpm: number | boolean | null
  beats_per_bar: number | boolean | null
  measures: number | boolean | null
  files: ScoreFile[]
}

type ScoreSnapshot<T> = { job_id: string; value: T }

function renderScore(jobId: string, score: ScoreInputs) {
  return {
    ...score,
    tempo_bpm: score.tempo_bpm === null ? null : Number(score.tempo_bpm),
    beats_per_bar: score.beats_per_bar === null ? null : Number(score.beats_per_bar),
    measures: score.measures === null ? null : Number(score.measures),
    files: score.files.map(file => {
      // Match the original UTF-8 URL encoding for download filenames.
      const filename = encodeURIComponent(file.filename).replace(/[!'()*]/g,
        char => `%${char.charCodeAt(0).toString(16).toUpperCase()}`)
      return { ...file, url: `/api/music-tools/jobs/${jobId}/score/file/${filename}` }
    }),
  }
}

const viewDefaults = {
  mediaType: 'application/vnd.codeyun.music-score-view+json',
  nativeHeader: 'X-CodeYun-Music-Score-View',
  maxBytes: 4 * 1024 * 1024,
  loopbackOnly: true,
  preserveCacheControl: true,
}

export const musicScoreListProjection: JsonBodyProjection = {
  ...viewDefaults,
  transform(body) {
    const { job_id, value: scores } = body as ScoreSnapshot<(ScoreInputs | null)[]>
    return { scores: scores.filter(score => score !== null).map(score => renderScore(job_id, score)) }
  },
}

export const musicScoreDetailProjection: JsonBodyProjection = {
  ...viewDefaults,
  transform(body) {
    const { job_id, value: score } = body as ScoreSnapshot<ScoreInputs>
    return renderScore(job_id, score)
  },
}
