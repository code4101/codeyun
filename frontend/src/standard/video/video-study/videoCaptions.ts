import type { Segment } from './transcriptParagraphs'

const tracks = new WeakMap<HTMLVideoElement, { source: readonly Segment[]; track: TextTrack }>()

/** 原生字幕轨道画在视频内，也能跟随原生全屏；烧录在画面里的字幕无法由播放器关闭。 */
export function setVideoCaptions(media: HTMLVideoElement, segments: readonly Segment[], enabled: boolean) {
  let saved = tracks.get(media)
  if (!saved) {
    saved = { source: [], track: media.addTextTrack('subtitles', '研读字幕', 'zh') }
    tracks.set(media, saved)
  }
  if (enabled && saved.source !== segments) {
    for (const cue of Array.from(saved.track.cues || [])) saved.track.removeCue(cue)
    for (const s of segments) if (s.end > s.start) saved.track.addCue(new VTTCue(s.start, s.end, s.text))
    saved.source = segments
  }
  saved.track.mode = enabled ? 'showing' : 'disabled'
}
