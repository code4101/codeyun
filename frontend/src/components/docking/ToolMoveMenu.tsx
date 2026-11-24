import React, { useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { dockSideLabels, dockSides, type DockSide } from './dockLayout'
import styles from './singleToolDock.module.css'

export function ToolMoveMenu({ x, y, trigger, side, title, close, move }: {
  x: number
  y: number
  trigger: HTMLButtonElement
  side: DockSide
  title: string
  close: () => void
  move: (side: DockSide) => void
}) {
  const menu = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = menu.current
    if (!element) return
    element.style.left = `${Math.max(4, Math.min(x, window.innerWidth - element.offsetWidth - 4))}px`
    element.style.top = `${Math.max(4, Math.min(y, window.innerHeight - element.offsetHeight - 4))}px`
    element.querySelector('button')?.focus()
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !element.contains(event.target)) close()
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('resize', close)
    }
  }, [x, y, close])

  return createPortal(<div ref={menu} className={styles.menu} role="menu" aria-label={`${title}工具菜单`}
    onContextMenu={event => event.preventDefault()} onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) close()
    }} onKeyDown={event => {
      if (event.key === 'Escape') {
        event.preventDefault()
        trigger.focus()
        close()
      }
      if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        event.preventDefault()
        const buttons = [...event.currentTarget.querySelectorAll('button')]
        const index = buttons.indexOf(event.target as HTMLButtonElement)
        buttons[(index + buttons.length + (event.key === 'ArrowUp' ? -1 : 1)) % buttons.length]?.focus()
      }
    }}>
    {dockSides.filter(destination => destination !== side).map(destination => <button type="button" role="menuitem" key={destination}
      onClick={() => { move(destination); close() }}>移到{dockSideLabels[destination]}</button>)}
  </div>, document.body)
}
