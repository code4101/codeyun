import React, { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { dockSideLabels, dockSides, type DockSide } from './dockLayout'
import styles from './singleToolDock.module.css'

export function ToolMoveMenu({ x, y, trigger, side, title, close, move, nested = false }: {
  x: number
  y: number
  trigger: HTMLButtonElement
  side: DockSide
  title: string
  close: () => void
  move: (side: DockSide) => void
  nested?: boolean
}) {
  const menu = useRef<HTMLDivElement>(null)
  const submenu = useRef<HTMLDivElement>(null)
  const moveButton = useRef<HTMLButtonElement>(null)
  const focusSubmenu = useRef(false)
  const [expanded, setExpanded] = useState(false)
  const destinations = dockSides.filter(destination => destination !== side)
  useLayoutEffect(() => {
    const element = menu.current
    if (!element) return
    element.style.left = `${Math.max(4, Math.min(x, window.innerWidth - element.offsetWidth - 4))}px`
    element.style.top = `${Math.max(4, Math.min(y, window.innerHeight - element.offsetHeight - 4))}px`
    if (nested) {
      const theme = getComputedStyle(trigger)
      for (const token of ['--reader-panel', '--reader-text', '--reader-border', '--reader-hover']) {
        element.style.setProperty(token, theme.getPropertyValue(token))
      }
    }
    element.querySelector('button')?.focus()
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !element.contains(event.target)) close()
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('resize', close)
    if (nested) window.addEventListener('scroll', close, true)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('resize', close)
      if (nested) window.removeEventListener('scroll', close, true)
    }
  }, [x, y, close, nested, trigger])

  useLayoutEffect(() => {
    const parent = menu.current?.getBoundingClientRect()
    const child = submenu.current
    if (!parent || !child) return
    child.dataset.opensLeft = String(parent.right + child.offsetWidth > innerWidth - 4)
    child.style.top = `${Math.max(4 - parent.top, Math.min(-1, innerHeight - parent.top - child.offsetHeight - 4))}px`
    if (focusSubmenu.current) child.querySelector('button')?.focus()
    focusSubmenu.current = false
  }, [expanded])

  function openSubmenu(focus: boolean) {
    if (focus && submenu.current) submenu.current.querySelector('button')?.focus()
    else focusSubmenu.current = focus
    setExpanded(true)
  }

  return createPortal(<div ref={menu} className={`${styles.menu}${nested ? ` ${styles.nestedMenu}` : ''}`} role="menu" aria-label={`${title}工具菜单`}
    onContextMenu={event => event.preventDefault()} onMouseLeave={() => {
      if (nested && !submenu.current?.contains(document.activeElement)) setExpanded(false)
    }} onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) close()
    }} onKeyDown={event => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        trigger.focus()
        close()
      }
      if (!nested && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
        event.preventDefault()
        const buttons = [...event.currentTarget.querySelectorAll('button')]
        const index = buttons.indexOf(event.target as HTMLButtonElement)
        buttons[(index + buttons.length + (event.key === 'ArrowUp' ? -1 : 1)) % buttons.length]?.focus()
      }
    }}>
    {nested ? <>
      <button ref={moveButton} type="button" role="menuitem" aria-haspopup="menu" aria-expanded={expanded}
        onMouseEnter={() => openSubmenu(false)} onClick={() => openSubmenu(true)} onKeyDown={event => {
          if (event.key === 'ArrowRight' || event.key === 'ArrowDown') { event.preventDefault(); openSubmenu(true) }
        }}>移动<span aria-hidden="true">›</span></button>
      {expanded && <div ref={submenu} className={styles.moveSubmenu} role="menu" aria-label="移动到" onKeyDown={event => {
        if (event.key === 'ArrowLeft') {
          event.preventDefault()
          moveButton.current?.focus()
          setExpanded(false)
        }
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault()
          const buttons = [...event.currentTarget.querySelectorAll('button')]
          const index = buttons.indexOf(event.target as HTMLButtonElement)
          buttons[(index + buttons.length + (event.key === 'ArrowDown' ? 1 : -1)) % buttons.length]?.focus()
        }
      }}>{destinations.map(destination => <button type="button" role="menuitem" key={destination}
        onClick={() => { move(destination); close() }}>{dockSideLabels[destination]}</button>)}</div>}
    </> : destinations.map(destination => <button type="button" role="menuitem" key={destination}
      onClick={() => { move(destination); close() }}>移到{dockSideLabels[destination]}</button>)}
  </div>, document.body)
}
