import React, { type CSSProperties } from 'react'
import type { ZaohuaHerb } from '@/api/zaohua'
import './herbShapePreview.css'

export function HerbShapePreview({ shape, label, color }: { shape: ZaohuaHerb['shape']; label: string; color: string }) {
  if (!shape?.cells.length) return <span className="shape-empty">—</span>
  const width = Math.max(1, shape.width || 1)
  const height = Math.max(1, shape.height || 1)
  const occupied = new Set(shape.cells.map(([x, y]) => `${x}:${y}`))
  const style = {
    '--shape-color': color,
    '--shape-columns': String(width),
    '--shape-rows': String(height),
    '--shape-width': `calc(${width} * var(--zaohua-shape-cell-size, 32px))`,
    '--shape-height': `calc(${height} * var(--zaohua-shape-cell-size, 32px))`,
  } as CSSProperties

  return <div className="shape-preview" style={style} role="img" aria-label={`${label}占格形状`}>
    {shape.image_url ? <img className="shape-image" src={shape.image_url} alt="" /> : <div className="shape-grid" aria-hidden="true">
      {Array.from({ length: width * height }, (_, index) =>
        <span key={index} className={occupied.has(`${index % width}:${Math.floor(index / width)}`) ? 'filled' : undefined} />)}
    </div>}
  </div>
}
