import type { JsonBodyProjection } from '../web/forward-python.mts'

export const personalSubtitlesPath = /^\/api\/video-study\/[^/]+\/my-subtitles$/

type SubtitleCue = { id: string; start: number; end: number; text: string; sourceText: string;
  facts: Record<string, unknown>; fragments: unknown[] }

type SubtitleSnapshot = { revision: number; schema: string; sourceDigest: string; cues: SubtitleCue[]; blocks: unknown[] }

export const personalSubtitlesProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.personal-subtitle-snapshot+json',
  nativeHeader: 'X-CodeYun-Personal-Subtitle',
  maxBytes: 8 * 1024 * 1024,
  loopbackOnly: true,
  preserveCacheControl: true,
  transform(body) {
    const { revision, schema, sourceDigest, cues, blocks } = body as SubtitleSnapshot
    return {
      revision,
      segments: cues.map(({ facts, start, end, text, sourceText, fragments }) => ({
        ...facts, start, end, text,
        ...(text === sourceText && fragments.length ? { fragments } : {}),
      })),
      document: { schema, sourceDigest, cues: cues.map(({ id, start, end }) => ({ id, start, end })), blocks },
    }
  },
}
