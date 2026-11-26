import React, { useId, useMemo, useSyncExternalStore, type CSSProperties } from 'react'
import type { createMusicScoreWorkspace } from './musicScoreWorkspace'
import {
  activePitches, buildJianpuDraft, isPianoStemScoreKind, pianoKeyCount, pianoKeys, scoreKinds, visibleRollNotes, type ScoreKind,
} from './musicScoreModel'
import { MusicPlayButton, usePlaybackScrub } from './MusicPlaybackControls'
import { formatPlaybackTime } from './musicPlayback'
import './musicScorePanel.css'

const modes = Object.entries(scoreKinds) as Array<[ScoreKind, string]>

function ScoreTransport({ time, duration, seek }: { time: number; duration: number; seek: (seconds: number) => void }) {
  const { position, rangeProps } = usePlaybackScrub(time, duration, seek)
  return (
    <div className="score-transport">
      <span className="time-text">{formatPlaybackTime(position)}</span>
      <input {...rangeProps} aria-label="谱面进度" />
      <span className="time-text">{formatPlaybackTime(duration)}</span>
    </div>
  )
}

export function MusicScorePanel({ workspace, hasPianoTrack }: {
  workspace: ReturnType<typeof createMusicScoreWorkspace>
  hasPianoTrack: boolean
}) {
  const { kind, available, info, notes, loading, playing, time, duration } =
    useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)
  const groupName = useId()
  const pianoStem = isPianoStemScoreKind(kind)
  const jianpu = useMemo(() => buildJianpuDraft(notes, info?.kind), [notes, info?.kind])
  if (!available.length && !pianoStem) {
    return loading ? <section className="score-panel score-loading">正在加载钢琴独奏谱</section> : null
  }

  const title = info?.title ?? scoreKinds[kind]
  const meta = info
    ? [info.version, info.beats_per_bar && `${info.beats_per_bar}拍`, info.measures && `${info.measures} 小节`]
      .filter(Boolean).join(' · ') || scoreKinds[kind]
    : pianoStem
      ? hasPianoTrack ? '已切到 piano.mp3，等待生成 MIDI' : '当前结果没有钢琴音轨'
      : '未生成'
  const emptyText = pianoStem
    ? hasPianoTrack
      ? '当前还没有钢琴轨 MIDI。已切到只听 piano.mp3，可以先判断分离出的钢琴是否干净。'
      : '当前分轨结果没有 piano.mp3，需要先用六轨细分重新分离。'
    : '这个解析结果还没有可演奏谱面。'
  const keyboard = activePitches(notes, time)

  return (
    <section className="score-panel">
      <div className="score-toolbar">
        <div className="score-left">
          <MusicPlayButton
            playing={playing}
            label={playing ? '暂停谱面演奏' : '演奏谱面'}
            disabled={!notes.length}
            onClick={() => void workspace.togglePlayback()}
          />
          <div className="score-heading">
            <span className="score-title">{title}</span>
            <span className="score-meta">{meta}</span>
          </div>
        </div>
        <div className="score-tools">
          <div className="score-mode-tabs" role="radiogroup" aria-label="谱种">
            {modes.map(([value, label]) => (
              <label key={value} className="score-kind">
                <input
                  type="radio"
                  name={groupName}
                  value={value}
                  checked={value === kind}
                  onChange={() => workspace.changeKind(value)}
                />
                <span>{label}</span>
              </label>
            ))}
          </div>
          <div className="score-actions">
            {(['MusicXML', 'MIDI'] as const).map(label => {
              const file = info?.files.find(item => item.key === label.toLowerCase())
              return file ? <a key={label} className="score-link" href={file.url} target="_blank" rel="noreferrer">{label}</a> : null
            })}
          </div>
        </div>
      </div>
      {notes.length > 0 && <ScoreTransport key={kind} time={time} duration={duration} seek={workspace.seek} />}
      {jianpu && <div className="jianpu-line">{jianpu}</div>}
      {notes.length > 0 ? (
        <div className="piano-roll" style={{ '--visible-keys': pianoKeyCount } as CSSProperties}>
          <div className="roll-lane">
            {visibleRollNotes(notes, time).map(note => (
              <span
                key={note.id}
                className={`roll-note ${note.hand}${note.active ? ' active' : ''}`}
                style={{ left: `${note.left}%`, width: `${note.width}%`, top: note.top, height: note.height }}
              />
            ))}
          </div>
          <div className="piano-keyboard">
            {pianoKeys.map(key => (
              <span
                key={key.note}
                className={`piano-key${key.black ? ' black' : ''}${keyboard.has(key.note) ? ' active' : ''}`}
                title={key.name}
              />
            ))}
          </div>
        </div>
      ) : <div className="score-empty">{emptyText}</div>}
    </section>
  )
}
