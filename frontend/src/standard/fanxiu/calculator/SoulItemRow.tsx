import React, { useEffect, useRef, useState, type CSSProperties } from 'react'
import { colors, itemScore, shapes, type SoulItem } from './soulLayout'

const dragType = 'text/codeyun-soul-row'

function ShapePreview({ code }: { code: string }) {
  if (code === 'custom') return <span aria-hidden="true">✎</span>
  const lines = code.split(';')
  const width = Math.max(...lines.map(line => line.length), 1)
  return <span className="soul-shape-preview" aria-hidden="true" style={{
    gridTemplateColumns: `repeat(${width}, 1fr)`, gridTemplateRows: `repeat(${lines.length}, 1fr)`,
  }}>
    {lines.flatMap((line, row) => line.padEnd(width, '0').split('').map((cell, col) =>
      <i key={row * width + col} data-filled={cell === '1'} />))}
  </span>
}

function flip(code: string) {
  return code.split(';').map(row => [...row].reverse().join('')).join(';')
}

function rotate(code: string) {
  const lines = code.split(';')
  const width = Math.max(...lines.map(line => line.length))
  return Array.from({ length: width }, (_, col) =>
    lines.map((_, row) => lines[lines.length - 1 - row]?.[col] ?? '0').join('')).join(';')
}

export function SoulItemRow({ item, index, update, remove, moveBefore, moveBy }: {
  item: SoulItem; index: number; update: (next: SoulItem) => void; remove: () => void
  moveBefore: (id: string, before: string) => void; moveBy: (id: string, step: number) => void
}) {
  const [open, setOpen] = useState(false)
  const popup = useRef<HTMLDivElement>(null)
  const fieldLabel = `兽魂 ${index + 1}`
  const selected = shapes.find(shape => shape.code === item.code)?.label ?? '自定义'

  useEffect(() => {
    if (!open) return
    function outside(event: globalThis.PointerEvent) {
      if (event.target instanceof Node && !popup.current?.contains(event.target)) setOpen(false)
    }
    window.addEventListener('pointerdown', outside)
    return () => window.removeEventListener('pointerdown', outside)
  }, [open])

  return <div className="soul-row" data-item={item.id} onDragOver={event => {
    if (event.dataTransfer.types.includes(dragType)) event.preventDefault()
  }} onDrop={event => {
    const id = event.dataTransfer.getData(dragType)
    if (!id) return
    event.preventDefault()
    moveBefore(id, item.id)
  }}>
    <div className="soul-order">
      <button type="button" draggable aria-label={`移动${fieldLabel}`} title="拖动或用方向键排序"
        onDragStart={event => { event.dataTransfer.setData(dragType, item.id); event.dataTransfer.effectAllowed = 'move' }}
        onKeyDown={event => {
          const step = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0
          if (step) { event.preventDefault(); moveBy(item.id, step) }
        }}>≡</button>
      <span className="soul-item-number" style={{ backgroundColor: colors[index % colors.length] } as CSSProperties}>{index + 1}</span>
    </div>
    {item.isCustomMode
      ? <div className="soul-shape">
        <button type="button" aria-label={`${fieldLabel}返回预设模式`}
          onClick={() => update({ ...item, code: '11;11', isCustomMode: false })}>↩</button>
        <textarea rows={2} spellCheck={false} aria-label={`${fieldLabel}自定义形状`} value={item.customVal}
          placeholder={'.#\n##'} onChange={event => update({ ...item, customVal: event.target.value })} />
      </div>
      : <div className="soul-shape">
        <div className="soul-palette-anchor" ref={popup} onKeyDown={event => {
          if (event.key === 'Escape') { setOpen(false); popup.current?.querySelector('button')?.focus() }
        }}>
          <button type="button" className="soul-shape-trigger" aria-label={`${fieldLabel}形状，${selected}`}
            aria-expanded={open} onClick={() => setOpen(value => !value)}><ShapePreview code={item.code} /> {selected} ▾</button>
          {open && <div className="soul-palette" role="group" aria-label="选择形状">
            {shapes.map(shape => <button key={shape.code} type="button" onClick={() => {
              setOpen(false)
              update(shape.code === 'custom' ? { ...item, isCustomMode: true } : { ...item, code: shape.code })
            }}><ShapePreview code={shape.code} />{shape.label}</button>)}
          </div>}
        </div>
        <button type="button" aria-label={`${fieldLabel}顺时针旋转`} title="顺时针旋转 90°"
          onClick={() => update({ ...item, code: rotate(item.code) })}>↻</button>
        <button type="button" aria-label={`${fieldLabel}左右翻转`} onClick={() => update({ ...item, code: flip(item.code) })}>⇄</button>
      </div>}
    <input type="number" step="any" min="0" aria-label={`${fieldLabel}评分`} value={item.score}
      onChange={event => update({ ...item, score: itemScore(event.target.value) })} />
    <button type="button" className="soul-delete" aria-label={`删除${fieldLabel}`} onClick={remove}>删除</button>
  </div>
}
