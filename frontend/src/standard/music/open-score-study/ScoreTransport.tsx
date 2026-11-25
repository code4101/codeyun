import React, { useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { getAudioContextConstructor } from './scoreInstruments'
import { formatTime } from './scoreModel'
import type { createScorePlayer } from './scorePlayer'

export function ScoreTransport({ player, duration, available, children }: {
  player: ReturnType<typeof createScorePlayer>; duration: number; available: boolean; children: ReactNode
}) {
  const { time, status, error } = useSyncExternalStore(player.subscribe, player.getSnapshot)
  const [draft, setDraft] = useState<number | null>(null)
  const dragging = useRef(false)
  const supported = Boolean(getAudioContextConstructor())
  const shown = draft ?? time
  const button = status === 'preparing' ? '取消播放' : status === 'playing' ? '暂停' : '播放'

  function finish(value: number) {
    if (!dragging.current) return
    dragging.current = false
    setDraft(null)
    player.seek(value)
  }

  if (!supported) return <p className="status-panel warning" role="status">当前浏览器不支持 Web Audio 试听，仍可查看声部和总谱。</p>
  return <>
    <section className="transport-panel" aria-label="播放控制">
      <button type="button" className="transport-play" aria-label={button} title={button} disabled={!available || duration <= 0}
        onClick={() => { if (status === 'paused') void player.play(); else player.pause() }}>
        <span aria-hidden="true">{status === 'playing' ? 'Ⅱ' : status === 'preparing' ? '■' : '▶'}</span>
      </button>
      <span className="time-text" aria-label="当前时间">{formatTime(shown)}</span>
      <input className="timeline-slider" type="range" aria-label="试听进度" min={0} max={duration} step={.05} value={shown} disabled={duration <= 0}
        onPointerDown={() => { dragging.current = true }} onPointerUp={event => finish(event.currentTarget.valueAsNumber)}
        onPointerCancel={() => { dragging.current = false; setDraft(null) }} onBlur={event => finish(event.currentTarget.valueAsNumber)}
        onChange={event => {
          const value = event.currentTarget.valueAsNumber
          if (dragging.current) setDraft(value)
          else player.seek(value)
        }} />
      <span className="time-text" aria-label="总时长">{formatTime(duration)}</span>
      <div className="transport-mix" role="group" aria-label="独听快捷操作">{children}</div>
    </section>
    {status === 'preparing' && <p className="status-panel" role="status">正在准备乐器音色…</p>}
    {error && <p className="status-panel error" role="alert">{error}</p>}
  </>
}
