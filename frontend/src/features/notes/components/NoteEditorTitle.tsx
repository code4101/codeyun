import React, { useLayoutEffect, useRef, useState } from 'react'
import { formatNoteDateTime, formatNoteDateTimeDetailed } from '@/utils/dateFormat'
import './noteEditorTitle.css'

export interface NoteEditorTitleProps {
  identity: string
  value: string
  updatedAt: number
  readonly: boolean
  docked: boolean
  presentation: boolean
  onEdit: () => void
  onEndEdit: () => void
  onChange: (value: string) => void
}

export function NoteEditorTitle({ identity, value, updatedAt, readonly, docked, presentation,
  onEdit, onEndEdit, onChange }: NoteEditorTitleProps) {
  const [active, setActive] = useState<string | null>(null)
  const [draft, setDraft] = useState(value)
  const input = useRef<HTMLInputElement>(null)
  const dockEditing = docked && !readonly && active === identity
  const canRename = docked && !readonly
  useLayoutEffect(() => { setDraft(value) }, [identity, value])
  useLayoutEffect(() => { if (readonly || active !== identity) setActive(null) }, [identity, readonly, active])
  useLayoutEffect(() => { if (dockEditing) { input.current?.focus(); input.current?.select() } }, [dockEditing])

  return <div className={`note-editor-title primary-row${docked ? ' is-tool-title' : ''}`}>
    {(docked ? dockEditing : !presentation) ? <input ref={input} className="title-input" type="text" placeholder="节点标题"
      aria-label="节点标题" readOnly={readonly} value={draft} onFocus={onEdit}
      onChange={event => { const next = event.currentTarget.value; setDraft(next); onChange(next) }}
      onBlur={() => { setActive(null); onEndEdit() }} onKeyDown={event => {
        if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
        event.preventDefault()
        event.currentTarget.blur()
      }} /> : <h1 className="readonly-title" tabIndex={canRename ? 0 : undefined}
      onDoubleClick={event => { if (canRename) { event.stopPropagation(); setActive(identity) } }}
      onKeyDown={event => {
        if (event.key !== 'Enter' || !canRename) return
        event.preventDefault()
        setActive(identity)
      }} onMouseEnter={event => {
        const title = event.currentTarget
        if (title.scrollWidth > title.clientWidth) title.title = value
        else title.removeAttribute('title')
      }}>{value || '未命名文档'}</h1>}
    <span className="header-updated-at" title={`更新时间：${formatNoteDateTime(updatedAt)}`}>
      {formatNoteDateTimeDetailed(updatedAt, 'minute')}
    </span>
  </div>
}
