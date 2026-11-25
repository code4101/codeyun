import React, { useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { displayLabels, type DisplayKey, type MapDisplay } from './mapDisplay'
import './mapDisplayMenu.css'

const flatKeys: DisplayKey[] = ['autoRegions', 'adminBoundaries', 'adminNames', 'countries']

export function MapDisplayMenu({ x, y, flat, settings, toggle, close }: {
  x: number; y: number; flat: boolean; settings: MapDisplay; toggle: (key: DisplayKey) => void; close: () => void
}) {
  const panel = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = panel.current
    if (!element) return
    const bounds = element.getBoundingClientRect()
    element.style.left = `${Math.max(8, Math.min(x, window.innerWidth - bounds.width - 8))}px`
    element.style.top = `${Math.max(8, Math.min(y, window.innerHeight - bounds.height - 8))}px`
    element.querySelector('input')?.focus()
    const outside = (event: PointerEvent) => { if (event.target instanceof Node && !element.contains(event.target)) close() }
    document.addEventListener('pointerdown', outside, true)
    return () => document.removeEventListener('pointerdown', outside, true)
  }, [x, y, close])
  const keys = flat ? flatKeys : Object.keys(displayLabels) as DisplayKey[]
  return createPortal(<div ref={panel} className="map-display-menu" role="dialog" aria-label="地图显示"
    onContextMenu={event => event.preventDefault()} onKeyDown={event => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
    }}>
    <strong>地图显示</strong>
    {keys.map(key => <label key={key}><input type="checkbox" checked={settings[key]} onChange={() => toggle(key)} />{displayLabels[key]}</label>)}
  </div>, document.body)
}
