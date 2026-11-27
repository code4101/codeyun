import React, { useState } from 'react'
import { localTimeText, replaceLocalDate, replaceLocalTime } from '@/utils/smartTime'
import { formatNoteProgress, NOTE_PROGRESS_HELP, NOTE_PROGRESS_PRESETS, parseNoteProgress } from '../noteProgress'
import { InlineNoteValue } from './InlineNoteValue'
import './notePropertyFields.css'

export interface NoteScalarFieldsProps {
  identity: string
  start: number
  weight: number
  privacy?: number
  readonly?: boolean
  onStart: (value: number, part: 'date' | 'time') => void
  onWeight: (value: number) => void
  onPrivacy: (value: number) => void
}

function formatStartDate(timestamp: number) {
  const date = new Date(timestamp || 0)
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('/')
}

const validWeight = (value: string) => /^[+-]?\d+$/.test(value) && Number.isSafeInteger(Number(value))
const validPrivacy = (value: string) => /^\d+$/.test(value) && Number.isSafeInteger(Number(value))

export function NoteScalarFields({ identity, start, weight, privacy, readonly, onStart, onWeight, onPrivacy }: NoteScalarFieldsProps) {
  const date = formatStartDate(start)
  const time = localTimeText(start)
  return <>
    <div className="note-start-field">
      <span className="note-property-label">起始:</span>
      <InlineNoteValue identity={identity} label="起始日期" value={date} displayValue={date.slice(5)} hint={date}
        className="note-start-date" readonly={readonly} validate={text => replaceLocalDate(start, text) !== null}
        onCommit={text => { const next = replaceLocalDate(start, text); if (next !== null) onStart(next, 'date') }} />
      <InlineNoteValue identity={identity} label="起始时间" value={time} displayValue={time.slice(0, 5)}
        hint={`${time}；双击编辑，支持1610等简写，未输入部分保留原值`} className="note-start-time"
        readonly={readonly} validate={text => replaceLocalTime(start, text) !== null}
        onCommit={text => { const next = replaceLocalTime(start, text); if (next !== null) onStart(next, 'time') }} />
    </div>
    <div className="note-number-field">
      <span className="note-property-label">权重:</span>
      <InlineNoteValue identity={identity} label="权重" value={weight} readonly={readonly} inputMode="numeric"
        validate={validWeight} onCommit={value => onWeight(Number(value))} />
    </div>
    {privacy !== undefined && <div className="note-number-field">
      <span className="note-property-label">私密:</span>
      <InlineNoteValue identity={identity} label="私密" value={privacy} readonly={readonly} inputMode="numeric"
        validate={validPrivacy} onCommit={value => onPrivacy(Number(value))} />
    </div>}
  </>
}

export interface NoteProgressFieldProps {
  value: string
  identity: string
  readonly?: boolean
  onCommit: (value: string) => void
  onPreset: (value: string) => void
  onEdit: () => void
  onCancel: () => void
}

const validProgress = (value: string) => parseNoteProgress(value).kind !== 'invalid'

export function NoteProgressField({ value, identity, readonly, onCommit, onPreset, onEdit, onCancel }: NoteProgressFieldProps) {
  const [editing, setEditing] = useState<string | null>(null)
  const progress = parseNoteProgress(value)
  const editingCurrent = editing === identity && !readonly
  return <span className="note-progress-field">
    <InlineNoteValue value={value} displayValue={formatNoteProgress(value, progress)} identity={identity} label="进度"
      readonly={readonly} validate={validProgress} hint={NOTE_PROGRESS_HELP}
      className={progress.discarded && !editingCurrent ? 'is-discarded' : undefined}
      onEdit={() => { setEditing(identity); onEdit() }} onCancel={() => { setEditing(null); onCancel() }}
      onCommit={next => { setEditing(null); onCommit(next) }} />
    {!readonly && !editingCurrent && <span className="progress-presets">
      <select className="progress-presets-trigger" value="" aria-label="进度常用值"
        title={NOTE_PROGRESS_HELP} onChange={event => {
          const next = NOTE_PROGRESS_PRESETS.find(({ label }) => label === event.currentTarget.value)
          if (next) onPreset(next.label)
        }}>
        <option value="" hidden />
        {NOTE_PROGRESS_PRESETS.map(({ value, label }) => <option key={value} value={label}>{label}</option>)}
      </select>
      <span className="note-property-chevron" aria-hidden="true" />
    </span>}
  </span>
}
