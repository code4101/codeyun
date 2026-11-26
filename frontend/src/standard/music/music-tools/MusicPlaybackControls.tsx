import React, { useRef, useState, type CSSProperties } from 'react'
import './musicPlaybackControls.css'

const clampProgress = (progress: number) => Math.min(1, Math.max(0, progress))
export const playbackPercentage = (progress: number) => `${clampProgress(progress) * 100}%`
export const playbackRangeStyle = (progress: number) => ({
  '--music-range-progress': playbackPercentage(progress),
  '--music-range-thumb-offset': `${(clampProgress(progress) - 0.5) * 20}px`,
}) as CSSProperties

export function usePlaybackScrub(time: number, duration: number, seek: (seconds: number) => void) {
  const [draft, setDraft] = useState<number | null>(null)
  const scrubbing = useRef(false)
  const position = draft ?? time

  function clearScrub() {
    scrubbing.current = false
    setDraft(null)
  }

  const rangeProps: React.InputHTMLAttributes<HTMLInputElement> = {
    className: 'timeline music-range',
    type: 'range',
    min: 0,
    max: duration || 1,
    step: 0.05,
    value: position,
    style: playbackRangeStyle(position / (duration || 1)),
    onPointerDown(event) {
      if (event.button !== 0) return
      event.currentTarget.setPointerCapture(event.pointerId)
      scrubbing.current = true
      setDraft(event.currentTarget.valueAsNumber)
    },
    onChange(event) {
      if (scrubbing.current) setDraft(event.currentTarget.valueAsNumber)
      else seek(event.currentTarget.valueAsNumber)
    },
    onPointerUp(event) {
      if (!scrubbing.current) return
      seek(event.currentTarget.valueAsNumber)
      clearScrub()
    },
    onPointerCancel: clearScrub,
    onLostPointerCapture: clearScrub,
  }

  return { position, rangeProps }
}

export function MusicPlayButton({ playing, label, disabled, onClick }: {
  playing: boolean
  label: string
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <button className="music-play-button" type="button" title={label} aria-label={label} disabled={disabled} onClick={onClick}>
      <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinejoin="round">
        <circle cx="12" cy="12" r="10" />
        {playing ? <path d="M9 7v10m6-10v10" /> : <path d="m10 7 6 5-6 5Z" />}
      </svg>
    </button>
  )
}
