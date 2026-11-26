import React, { useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { fromHex, resolveMappedStandardColorInfo, searchStandardColors, toHex } from '../colorToolkit'
import { parseQuickColorInput, quickPaletteRows } from './standardColorPickerModel'
import './standardColorPicker.css'

interface Props {
  value: string
  onChange: (hex: string) => void
  label: string
  title?: string
  disabled?: boolean
  className?: string
  style?: CSSProperties
  children: ReactNode
  open?: boolean
  onOpenChange?: (open: boolean) => void
  portalContainer?: React.RefObject<HTMLElement | null>
}

export function StandardColorPicker({
  value, onChange, label, title, disabled, className, style, children, open, onOpenChange, portalContainer,
}: Props) {
  const [initial, setInitial] = useState<string | null>(null)
  const anchor = useRef<HTMLButtonElement>(null)
  const id = useId()
  const visible = open ?? (initial !== null)
  function setOpen(next: boolean) {
    setInitial(next ? value : null)
    onOpenChange?.(next)
  }
  const close = (restoreFocus: boolean) => {
    setOpen(false)
    if (restoreFocus) anchor.current?.focus({ preventScroll: true })
  }
  return <>
    <button type="button" className={className} style={style} aria-label={label} title={title} disabled={disabled} aria-haspopup="dialog"
      aria-expanded={visible} aria-controls={visible ? id : undefined} ref={anchor}
      onClick={() => setOpen(!visible)}>{children}</button>
    {visible && !disabled && createPortal(<PickerPanel id={id} anchor={anchor} label={label} initial={initial ?? value}
      value={value} onChange={onChange} onClose={close} />, portalContainer?.current ?? anchor.current?.closest('dialog[open]') ?? document.body)}
  </>
}

function PickerPanel({ id, anchor, label, initial, value, onChange, onClose }: {
  id: string; anchor: React.RefObject<HTMLButtonElement | null>; label: string; initial: string; value: string
  onChange: (hex: string) => void; onClose: (restoreFocus: boolean) => void
}) {
  const panel = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  const input = useRef<HTMLInputElement>(null)
  const [keyword, setKeyword] = useState('')
  const [custom, setCustom] = useState(false)
  const parsed = useMemo(() => parseQuickColorInput(keyword), [keyword])
  const results = useMemo(() => searchStandardColors(keyword, 2, 8).filter(color => color.hex !== parsed), [keyword, parsed])
  const mapped = useMemo(() => resolveMappedStandardColorInfo(value, { range: 2, method: 'cie76' }), [value])
  const { r, g, b } = mapped.sourceColor
  const firstMatch = parsed ?? results[0]?.hex

  useLayoutEffect(() => { close.current = onClose })
  useLayoutEffect(() => {
    const button = anchor.current
    const surface = panel.current
    if (!button || !surface) return
    const position = () => {
      const rect = button.getBoundingClientRect()
      const height = surface.offsetHeight
      const top = rect.bottom + height + 14 <= innerHeight || rect.top < height + 14 ? rect.bottom + 6 : rect.top - height - 6
      surface.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - surface.offsetWidth - 8))}px`
      surface.style.top = `${Math.max(8, Math.min(top, innerHeight - height - 8))}px`
    }
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !surface.contains(event.target) && !button.contains(event.target)) close.current(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      event.preventDefault()
      close.current(true)
    }
    const observer = new ResizeObserver(position)
    observer.observe(surface)
    position()
    input.current?.focus({ preventScroll: true })
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [anchor])

  return <div id={id} ref={panel} className="react-color-picker" role="dialog" aria-label={label}>
    <CatalogViewport label="标准色选项" className="picker-scroll"><div className="picker-content">
    <div className="picker-current"><span style={{ backgroundColor: value }} /> <strong>{value}</strong> <span>RGB {r}, {g}, {b}</span></div>
    <div className="picker-swatches" role="group" aria-label="预设色板">
      {quickPaletteRows.flatMap((row, index) => row.map(swatch => <button key={`${index}-${swatch.hex}`} type="button"
        aria-pressed={swatch.hex === value} aria-label={`${swatch.label} ${swatch.hex}`} title={`${swatch.label} ${swatch.hex}`}
        style={{ backgroundColor: swatch.hex }} onClick={() => onChange(swatch.hex)} />))}
    </div>
    <form className="picker-search" onSubmit={event => { event.preventDefault(); if (firstMatch) onChange(firstMatch) }}>
      <input ref={input} type="search" aria-label="名称 / HEX / RGB" placeholder="名称 / HEX / RGB" value={keyword}
        onChange={event => setKeyword(event.target.value)} />
      <button type="submit" disabled={!firstMatch}>匹配</button>
    </form>
    {keyword.trim() && (firstMatch ? <div className="picker-results">
      {parsed && <button type="button" onClick={() => onChange(parsed)}><span style={{ background: parsed }} />使用输入色 {parsed}</button>}
      {results.map(color => <button key={color.hex} type="button" onClick={() => { setKeyword(color.displayName); onChange(color.hex) }}>
        <span style={{ background: color.hex }} />{color.displayName} {color.hex}</button>)}
    </div> : <p>没有匹配的颜色</p>)}
    <button type="button" className="picker-mapped" disabled={mapped.isExact} onClick={() => onChange(mapped.mappedColor.hex)}>
      <span style={{ background: mapped.mappedColor.hex }} />{mapped.mappedColor.displayName} {mapped.mappedColor.hex} · 距离 {mapped.distance.toFixed(2)}
    </button>
    <button type="button" aria-expanded={custom} onClick={() => setCustom(current => !current)}>自定义颜色</button>
    {custom && <div className="picker-custom">
      <input type="color" value={value.toLowerCase()} aria-label="自定义颜色" onChange={event => onChange(toHex(fromHex(event.target.value)))} />
      <button type="button" onClick={() => onChange(initial)}>还原</button>
    </div>}
    <div className="picker-footer"><button type="button" onClick={() => onClose(true)}>确认</button></div>
    </div></CatalogViewport>
  </div>
}
