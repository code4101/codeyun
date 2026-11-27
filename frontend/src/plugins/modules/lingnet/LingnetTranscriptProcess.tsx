import React from 'react'
import './lingnetTranscriptProcess.css'

export function LingnetTranscriptProcess({ label, open, toggle }: {
  label: string
  open: boolean
  toggle(): void
}) {
  return <button type="button" aria-expanded={open} className="process-head" onClick={toggle}>
    {label}<span className="chevron">
      <svg className="ui-chevron" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
        <path d="m4.5 6.25 3.5 3.5 3.5-3.5" transform={open ? undefined : 'rotate(-90 8 8)'} />
      </svg>
    </span>
  </button>
}
