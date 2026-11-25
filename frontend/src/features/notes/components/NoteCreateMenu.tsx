import React, { useEffect, useRef } from 'react'
import './noteCreateMenu.css'

type Format = 'html' | 'plate'

export function NoteCreateMenu({ active, create }: { active: boolean; create: (format: Format) => void }) {
  const menu = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const element = menu.current
    if (!element) return
    if (!active) { element.open = false; return }
    function dismiss(event: PointerEvent) {
      if (element?.open && event.target instanceof Node && !element.contains(event.target)) element.open = false
    }
    document.addEventListener('pointerdown', dismiss)
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [active])

  function close() {
    if (menu.current) menu.current.open = false
    menu.current?.querySelector('summary')?.focus()
  }
  function select(format: Format) {
    close()
    create(format)
  }

  return <details ref={menu} className="note-create-menu" onKeyDown={event => {
    if (event.key !== 'Escape' || !event.currentTarget.open) return
    event.preventDefault()
    event.stopPropagation()
    close()
  }}>
    <summary>新建节点 <span aria-hidden="true">⌄</span></summary>
    <div className="note-create-options">
      <button type="button" onClick={() => select('html')}>HTML 富文本</button>
      <button type="button" onClick={() => select('plate')}>Plate 富文本（PG）</button>
    </div>
  </details>
}
