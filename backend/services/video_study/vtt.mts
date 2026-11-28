import type { BinaryBodyProjection } from '../web/forward-python.mts'

export const videoVttPath = /^\/api\/video-study\/[^/]+\/subtitles\.vtt$/

type Cue = [start: number, end: number, text: string]

function stamp(seconds: number): string {
  // Python round(float) rounds equally close integers to even, including negatives.
  const milliseconds = Math.abs(seconds * 1000)
  const whole = Math.floor(milliseconds)
  const remainder = milliseconds - whole
  const absolute = remainder > 0.5 || (remainder === 0.5 && whole % 2 === 1) ? whole + 1 : whole
  const rounded = BigInt(seconds < 0 ? -absolute : absolute)
  const hour = 3_600_000n
  const withinHour = (rounded % hour + hour) % hour
  const hours = (rounded - withinHour) / hour
  const minutes = withinHour / 60_000n
  const secondsPart = withinHour / 1000n % 60n
  const millisecondsPart = withinHour % 1000n
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:`
    + `${String(secondsPart).padStart(2, '0')}.${String(millisecondsPart).padStart(3, '0')}`
}

export const videoVttProjection: BinaryBodyProjection = {
  mediaType: 'application/vnd.codeyun.video-vtt-snapshot+json',
  outputMediaType: 'text/vtt; charset=utf-8',
  nativeHeader: 'X-CodeYun-Video-Vtt',
  loopbackOnly: true,
  preserveCacheControl: true,
  maxBytes: 4 * 1024 * 1024,
  transform(input) {
    const cues = (input as Cue[]).map(([start, end, text]) => `${stamp(start)} --> ${stamp(end)}\n${text}\n`)
    return Buffer.from(`WEBVTT\n\n${cues.join('\n')}`)
  },
}
