import React, { type CSSProperties } from 'react'
import { gradeMeterStyle } from './gradeMeterStyle'
import './gradeMeter.css'

export function GradeMeter({ rank, label, title, textColor, className = '' }: {
  rank?: number; label: string; title?: string; textColor?: string; className?: string
}) {
  return <span className={`grade-meter ${className}`} style={gradeMeterStyle(rank, textColor) as CSSProperties} title={title || label}>
    <span className="grade-meter-fill" aria-hidden="true" />
    <span className="grade-meter-label">{label}</span>
  </span>
}
