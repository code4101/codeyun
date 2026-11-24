import React, { type CSSProperties } from 'react'
import type { ZaohuaAlchemySolution } from '@/api/zaohua'
import './alchemyFormulaDiagram.css'

type Placement = ZaohuaAlchemySolution['placements'][number]
type Dimensions = { width: number; height: number }

export function AlchemyFormulaDiagram({ solution, yang, yin }: { solution: ZaohuaAlchemySolution; yang: Dimensions; yin: Dimensions }) {
  const longest = Math.max(yang.width, yang.height, yin.width, yin.height)
  const cellSize = longest >= 10 ? 16 : longest >= 7 ? 20 : 27
  return <div className="formula-boards">{(['yang', 'yin'] as const).map(side => {
    const { width, height } = side === 'yang' ? yang : yin
    const placements = solution.placements.filter(placement => placement.side === side && placement.cells.length)
    const occupied = new Set(placements.flatMap(placement => placement.cells.map(([x, y]) => `${x}:${y}`)))
    const label = side === 'yang' ? '阳' : '阴'
    return <section key={side} className="formula-board-wrap">
      <span className={`formula-side ${side}-text`}>{label}</span>
      <div className={`formula-board ${side}-board`} role="grid" aria-label={`${label}炉`}
        style={{ '--formula-columns': String(width), '--formula-cell-size': `${cellSize}px` } as CSSProperties}>
        {Array.from({ length: width * height }, (_, index) => <span key={index} role="gridcell"
          className={`formula-cell${occupied.has(`${index % width}:${Math.floor(index / width)}`) ? ' occupied' : ''}`} />)}
        {placements.map((placement, index) => <PlacedHerb key={`${placement.item_id}:${index}`} placement={placement} cellSize={cellSize} />)}
      </div>
    </section>
  })}</div>
}

function PlacedHerb({ placement, cellSize }: { placement: Placement; cellSize: number }) {
  const xs = placement.cells.map(([x]) => x)
  const ys = placement.cells.map(([, y]) => y)
  const minX = Math.min(...xs), minY = Math.min(...ys)
  const stride = cellSize + 2
  const boardSpan = (length: number) => length * stride - 2
  const width = boardSpan(Math.max(...xs) - minX + 1)
  const height = boardSpan(Math.max(...ys) - minY + 1)
  return <span className="formula-herb" role="img" aria-label={placement.name} title={placement.name}
    style={{ left: 5 + minX * stride, top: 5 + minY * stride, width, height }}>
    {placement.shape_image_url ? placement.cells.map(([x, y]) => {
      const left = (x - minX) * stride
      const top = (y - minY) * stride
      const style = {
        left, top, width: cellSize, height: cellSize,
        '--herb-image-width': `${boardSpan(placement.shape_width)}px`,
        '--herb-image-height': `${boardSpan(placement.shape_height)}px`,
        '--herb-image-left': `${width / 2 - left}px`,
        '--herb-image-top': `${height / 2 - top}px`,
        '--herb-rotation': `${placement.rotation}deg`,
      } as CSSProperties
      return <span className="formula-herb-cell" key={`${x}:${y}`} style={style}>
        <img src={placement.shape_image_url} alt="" aria-hidden="true" draggable={false} />
      </span>
    }) : <span>{placement.name.slice(0, 1)}</span>}
  </span>
}
