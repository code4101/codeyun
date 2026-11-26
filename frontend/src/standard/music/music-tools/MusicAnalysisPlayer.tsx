import React, { memo, useCallback } from 'react'
import type { MusicAudioFile, MusicStem } from '@/api/musicTools'
import { formatPlaybackTime, type createMusicPlayback } from './musicPlayback'
import { MusicPlayButton, playbackPercentage, playbackRangeStyle, usePlaybackScrub } from './MusicPlaybackControls'
import './musicAnalysisPlayer.css'

interface PlayerTrack {
  key: MusicStem
  label: string
  filename: string
  enabled: boolean
  volume: number
  peaks: readonly number[]
}

export interface MusicAnalysisPlayerProps {
  jobId: string
  filename: string
  model: string
  tracks: readonly PlayerTrack[]
  files: readonly MusicAudioFile[]
  time: number
  duration: number
  playing: boolean
  playback: ReturnType<typeof createMusicPlayback>
  setTrackEnabled: (stem: MusicStem, enabled: boolean) => void
  setTrackVolume: (stem: MusicStem, volume: number) => void
}

const WaveformBars = memo(function WaveformBars({ peaks }: { peaks: readonly number[] }) {
  return peaks.map((peak, index) => (
    <span key={index} className="waveform-bar" style={{ height: Math.max(2, Math.round(peak * 28)) }} />
  ))
})

function TrackAudio({ file, playback }: Pick<MusicAnalysisPlayerProps, 'playback'> & { file: MusicAudioFile }) {
  const { stem, url } = file
  const attach = useCallback((audio: HTMLAudioElement | null) => {
    if (audio) return playback.attach(stem, audio)
  }, [playback, stem])
  return (
    <audio
      ref={attach}
      hidden
      src={url}
      preload="metadata"
      onLoadedMetadata={event => playback.loadedMetadata(stem, event.currentTarget)}
      onTimeUpdate={event => playback.timeUpdate(stem, event.currentTarget)}
      onEnded={event => playback.ended(stem, event.currentTarget)}
    />
  )
}

export function MusicAnalysisPlayer({
  jobId, filename, model, tracks, files, time, duration, playing, playback, setTrackEnabled, setTrackVolume,
}: MusicAnalysisPlayerProps) {
  const { position, rangeProps } = usePlaybackScrub(time, duration, playback.seek)
  const playbackLabel = playing ? '暂停' : '播放'

  return (
    <>
      <div className="active-title">
        <div className="active-name">{filename}</div>
        <div className="active-meta">{model}</div>
      </div>
      <div className="transport">
        <MusicPlayButton playing={playing} label={playbackLabel} onClick={() => void playback.toggle()} />
        <span className="time-text">{formatPlaybackTime(position)}</span>
        <input {...rangeProps} aria-label="播放进度" />
        <span className="time-text">{formatPlaybackTime(duration)}</span>
      </div>
      <div className="stem-table">
        {tracks.map(track => (
          <div key={track.key} className={track.key === 'original' ? 'stem-row original-stem' : 'stem-row'}>
            <div className="stem-control-row">
              <button
                type="button"
                role="switch"
                className="stem-switch"
                aria-label={track.label}
                aria-checked={track.enabled}
                onClick={() => setTrackEnabled(track.key, !track.enabled)}
              />
              <div className="stem-heading">
                <span className="stem-title">{track.label}</span>
                <span className="stem-file">{track.filename || '未生成'}</span>
              </div>
              <input
                className="volume-slider music-range"
                type="range"
                aria-label={`${track.label}音量`}
                min={0}
                max={1}
                step={0.01}
                value={track.volume}
                style={playbackRangeStyle(track.volume)}
                onChange={event => setTrackVolume(track.key, event.currentTarget.valueAsNumber)}
              />
            </div>
            <div className="stem-wave-row">
              <button
                className="waveform"
                type="button"
                aria-label={`${track.label}波形`}
                disabled={!track.filename}
                onClick={event => {
                  if (!duration) return
                  const { left, width } = event.currentTarget.getBoundingClientRect()
                  if (!width) return
                  const fraction = event.detail ? (event.clientX - left) / width : 0.5
                  playback.seek(Math.min(1, Math.max(0, fraction)) * duration)
                }}
              >
                <WaveformBars peaks={track.peaks} />
                {duration > 0 && <span className="waveform-playhead" style={{ left: playbackPercentage(position / duration) }} />}
              </button>
            </div>
          </div>
        ))}
      </div>
      {files.map(file => <TrackAudio key={`${jobId}:${file.stem}:${file.url}`} playback={playback} file={file} />)}
    </>
  )
}
