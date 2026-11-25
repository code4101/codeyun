import React, { type CSSProperties } from 'react'
import { getNoteFormConfig } from '../nodeConfig'
import type { NoteProgress } from '../noteProgress'
import './noteVisuals.css'

const formIcons: Readonly<Record<string, string>> = {
  document: 'M4 2h7l3 3v9H4z M11 2v3h3 M6 8h6 M6 11h6',
  memo: 'M2 4h12v2a2 2 0 0 0 0 4v2H2v-2a2 2 0 0 0 0-4z M9 5.5v1 M9 8v1 M9 10.5v.5',
  music: 'M2 9V8a6 6 0 0 1 12 0v1 M2 9h3v4H2z M11 9h3v4h-3z',
  video: 'M5 4l7 4-7 4z',
  game: 'M3 13l6-6 3 3-6 6z M12 1v3 M14 3l1-1 M13 5h3 M9 3l1 1',
  book: 'M8 13V4 M1 3c2-1 5-1 7 1 2-2 5-2 7-1v9c-2-1-5-1-7 1-2-2-5-2-7-1z',
}

export function NoteFormIcon({ form, className }: { form?: string | null; className?: string }) {
  const icon = form && formIcons[getNoteFormConfig(form).id]
  if (!icon) return null
  return <svg className={className ? `note-form-icon ${className}` : 'note-form-icon'} viewBox="0 0 16 16" aria-hidden="true"><path d={icon} /></svg>
}

export function NoteProgressOutline({ progress }: { progress: NoteProgress }) {
  const magnitude = Math.min(Math.abs(progress.ratio ?? 0), 1e6)
  const showLeft = progress.kind === 'idea' || progress.kind === 'todo'
  if (!magnitude && !showLeft) return null
  return <span aria-hidden="true" className={`progress-outline react-note-progress${(progress.ratio ?? 0) < 0 ? ' is-unconfirmed' : ''}`}
    style={{ '--progress': magnitude } as CSSProperties}>
    {showLeft && <span className={progress.kind === 'idea' ? 'left is-idea' : 'left'} />}
    {magnitude > 0 && <span className="bottom" />}
    {magnitude > 1 && <><span className="right" /><span className="top" /></>}
  </span>
}
