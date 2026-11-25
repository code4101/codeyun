import React, { memo, useEffect, useMemo, useRef } from 'react'
import type { OpenScorePart } from '@/api/musicTools'
import { displayNotes } from './scoreModel'
import type { createScorePlayer } from './scorePlayer'

export const NoteLane = memo(function NoteLane({ part, duration, player }: {
  part: OpenScorePart; duration: number; player: ReturnType<typeof createScorePlayer>
}) {
  const lane = useRef<HTMLDivElement>(null)
  const notes = useMemo(() => displayNotes(part), [part])
  const scale = 100 / Math.max(duration, .01)

  useEffect(() => {
    const cells = lane.current?.children
    if (!cells) return
    const active = new Set<number>()
    function highlight() {
      const { time } = player.getSnapshot()
      for (const [index, note] of notes.entries()) {
        const playing = time >= note.start && time < note.start + note.duration
        if (playing === active.has(index)) continue
        cells?.item(index)?.classList.toggle('active', playing)
        if (playing) active.add(index)
        else active.delete(index)
      }
    }
    highlight()
    return player.subscribe(highlight)
  }, [notes, player])

  return <div className="part-timeline" aria-hidden="true" ref={lane}>
    {notes.map((note, index) => <span key={index} className="note-block"
      style={{ left: `${note.start * scale}%`, width: `${note.duration * scale}%` }} />)}
  </div>
})
