import React, { useEffect, useState } from 'react'
import type { OpenScoreWork } from '@/api/musicTools'
import { defaultPartVolume, isFoundationPart, isPrincipalPart, partGroup, selectedPartHint, studyGuide } from './scoreModel'
import { createScorePlayer, type TrackMix } from './scorePlayer'
import { ScoreTransport } from './ScoreTransport'
import { NoteLane } from './NoteLane'

const groupOrder = ['独奏', '弦乐', '木管', '铜管', '低音/节奏', '人声', '键盘', '其他']

export function ScoreStudy({ work }: { work: OpenScoreWork }) {
  const [player] = useState(() => createScorePlayer(work))
  const [mix, setMix] = useState(() => work.parts.map(part => ({ enabled: true, volume: defaultPartVolume(part) })))
  const [selectedIndex, setSelectedIndex] = useState(0)
  const [activeGroup, setActiveGroup] = useState('')
  const selected = work.parts[selectedIndex]
  const parts = work.parts
  const principal = parts.flatMap((part, index) => isPrincipalPart(part) ? [index] : [])
  const foundation = parts.flatMap((part, index) => isFoundationPart(part) ? [index] : [])
  const groups = groupOrder.map(name => ({ name, indexes: parts.flatMap((part, index) => partGroup(part) === name ? [index] : []) }))
    .filter(group => group.indexes.length > 0)
  const guide = studyGuide(work)

  useEffect(() => () => player.dispose(), [player])

  function updateMix(next: TrackMix[]) { player.setMix(next); setMix(next) }

  function editTrack(index: number, patch: Partial<TrackMix>) {
    updateMix(mix.map((track, key) => key === index ? { ...track, ...patch } : track))
    if (patch.enabled !== undefined) setActiveGroup('')
  }

  function solo(indexes: number[], group = '') {
    if (indexes.length === 0) return
    updateMix(mix.map((track, index) => ({ ...track, enabled: indexes.includes(index) })))
    setActiveGroup(group)
    setSelectedIndex(indexes[0]!)
  }

  const listenTasks = [
    principal.length ? `先点「只听主角」，抓住 ${principal.map(index => parts[index]!.name).join(' / ')} 的主题。`
      : `先独听 ${parts[0]?.name ?? '当前声部'}，抓住容易辨认的主题。`,
    foundation.length ? `再点「听骨架」，听 ${foundation.slice(0, 3).map(index => parts[index]!.name).join(' / ')} 的低音、节奏或重音。`
      : '观察这个乐器的音域、节奏和重复。',
    '最后逐个打开其他乐器，听完整织体如何叠起来。',
  ]

  return <>
    <ScoreTransport player={player} duration={work.duration} available={parts.length > 0}>
      <button type="button" onClick={() => { updateMix(mix.map(track => ({ ...track, enabled: true }))); setActiveGroup('') }}>全开</button>
      <button type="button" onClick={() => solo([selectedIndex])}>只听当前</button>
      {principal.length > 0 && <button type="button" onClick={() => solo(principal, '独奏')}>只听主角</button>}
      {foundation.length > 0 && <button type="button" onClick={() => solo(foundation, '低音/节奏')}>听骨架</button>}
    </ScoreTransport>
    {parts.length > 0 && <section className="study-guide" aria-label="拆听指南">
      <div><span>拆听目标</span><strong>{guide.goal}</strong></div>
      <div><span>建议顺序</span><strong>{guide.order}</strong></div>
      <div><span>当前编制</span><strong>{groups.map(group => `${group.name}${group.indexes.length}`).join(' · ')}</strong></div>
    </section>}
    {groups.length > 0 && <div className="group-solo-panel" role="group" aria-label="按组独听"><span>按组独听</span>
      {groups.map(group => <button key={group.name} type="button" className={activeGroup === group.name ? 'active' : ''}
        aria-pressed={activeGroup === group.name} onClick={() => solo(group.indexes, group.name)}>{group.name} {group.indexes.length}</button>)}
    </div>}
    <section className="mixer-panel" aria-label="乐器独听">
      <div className="section-title">乐器独听</div>
      <div className="part-list">{parts.map((part, index) => {
        const track = mix[index]!
        return <div key={index} className={`part-row${index === selectedIndex ? ' active' : ''}${track.enabled ? '' : ' muted'}`}>
          <input type="checkbox" className="part-switch" checked={track.enabled} aria-label={`播放 ${part.name}`} onChange={event => editTrack(index, { enabled: event.target.checked })} />
          <button type="button" className="part-heading" aria-pressed={index === selectedIndex} onClick={() => setSelectedIndex(index)}>
            <span className="part-name">{part.name}</span><span className="part-role">{part.role}</span>
          </button>
          <div className="part-focus">{part.range.join(' - ')} · {part.note_count} notes</div>
          <NoteLane part={part} duration={work.duration} player={player} />
          <input type="range" className="volume-slider" min={0} max={1} step={.01} value={track.volume} aria-label={`${part.name}音量`}
            onChange={event => editTrack(index, { volume: event.target.valueAsNumber })} />
        </div>
      })}</div>
    </section>
    {selected && <div className="analysis-grid">
      <section className="detail-panel"><div className="section-title">当前乐器</div><div className="part-detail">
        <div className="detail-heading"><span>{selected.name}</span><strong>{selected.role}</strong></div>
        <p>{selectedPartHint(selected)}</p><div className="listen-plan">{work.listen_focus.map(focus => <span key={focus}>{focus}</span>)}</div>
      </div></section>
      <section className="task-panel"><div className="section-title">赏析流程</div><div className="task-list">
        {listenTasks.map((task, index) => <div key={task} className="task-item"><span>{index + 1}</span><p>{task}</p></div>)}
      </div></section>
    </div>}
    <section className="source-panel"><div className="section-title">乐谱来源与许可</div><div className="source-detail">
      <span>{work.source_name} · {work.license_label}</span><span>MIDI 由后端缓存并解析。分轨试听优先使用 SoundFont 乐器采样。</span>
    </div></section>
  </>
}
