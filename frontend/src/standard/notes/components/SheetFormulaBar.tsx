import React, { useLayoutEffect, useRef, useState } from 'react'
import { createPortal, flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import './sheetFormulaBar.css'

type SheetView = 'sheet' | 'lookup'
type FormulaInput = {
  address: string
  value: string
  disabled: boolean
  readOnly: boolean
  inputRef: (node: HTMLInputElement | null) => void
  onChange: (value: string) => void
  onFocus: () => void
  onBlur: () => void
  onKeyDown: (event: KeyboardEvent) => void
  onCommit: () => void
  onReset: () => void
}

export interface SheetFormulaBarProps {
  title: string | null
  view: { value: SheetView; options: readonly { value: SheetView; label: string }[]; change: (view: SheetView) => void } | null
  formula: FormulaInput | null
  touchMenu: { buttonRef: (node: HTMLButtonElement | null) => void; open: (event: MouseEvent) => void } | null
  menu: { x: number; y: number; actions: readonly { label: string; run: () => void; disabled?: boolean }[] } | null
  openMenu: (event: MouseEvent, trigger: HTMLButtonElement) => void
  closeMenu: () => void
}

function FormulaField({ address, value, disabled, readOnly, inputRef, onChange, onFocus, onBlur, onKeyDown, onCommit, onReset, touchMenu }:
  FormulaInput & Pick<SheetFormulaBarProps, 'touchMenu'>) {
  const [draft, setDraft] = useState(value)
  useLayoutEffect(() => { setDraft(value) }, [value])

  function change(next: string) {
    setDraft(next)
    onChange(next)
  }

  return <>
    <div className="sheet-formula-address">{address || '--'}</div>
    {touchMenu && <button ref={touchMenu.buttonRef} type="button" className="sheet-context-menu-fallback"
      aria-label="打开右键菜单" onClick={event => touchMenu.open(event.nativeEvent)} onMouseDown={event => event.stopPropagation()}
      onTouchStart={event => event.stopPropagation()}>右键菜单</button>}
    <div className="sheet-formula-separator" />
    <span className="sheet-formula-prefix" aria-hidden="true">fx</span>
    <div className="sheet-formula-input">
      <input ref={inputRef} aria-label="公式栏" disabled={disabled} readOnly={readOnly} value={draft}
        onChange={event => change(event.currentTarget.value)} onFocus={onFocus} onBlur={onBlur}
        onKeyDown={event => {
          const key = event.nativeEvent
          if (key.isComposing || key.keyCode === 229) return
          onKeyDown(key)
          if (key.defaultPrevented) return
          if (key.key === 'Escape') {
            event.preventDefault()
            onReset()
          } else if (key.key === 'Enter' && !key.altKey && !key.ctrlKey && !key.metaKey && !key.shiftKey) {
            event.preventDefault()
            onCommit()
          }
        }} />
      {!disabled && !readOnly && draft && <button type="button" className="sheet-formula-clear" tabIndex={-1}
        aria-label="清空公式栏" onMouseDown={event => event.preventDefault()} onClick={() => change('')}>×</button>}
    </div>
  </>
}

export function SheetFormulaBar({ title, view, formula, touchMenu, menu, openMenu, closeMenu }: SheetFormulaBarProps) {
  const trigger = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const focusMenu = useRef(false)
  const hasTrigger = title !== null
  useLayoutEffect(() => {
    const button = trigger.current
    if (hasTrigger && button) return registerContextMenuSurface(button)
  }, [hasTrigger])
  useLayoutEffect(() => {
    if (menu && focusMenu.current) {
      menuRef.current?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus()
      focusMenu.current = false
    }
  }, [menu])

  return <>
    {title !== null && <button ref={trigger} type="button" className="sheet-name-menu-button"
      aria-label="打开工作表菜单" aria-expanded={!!menu} title={title}
      onClick={event => { focusMenu.current = event.detail === 0; openMenu(event.nativeEvent, event.currentTarget) }}
      onContextMenu={event => { focusMenu.current = false; openMenu(event.nativeEvent, event.currentTarget) }}>
      <span>{title}</span><span className="sheet-name-menu-caret" aria-hidden="true" />
    </button>}
    {view && <select className="sheet-workspace-view-select" aria-label="切换视图" value={view.value}
      onChange={event => {
        const option = view.options.find(item => item.value === event.currentTarget.value)
        if (option) view.change(option.value)
      }}>
      {view.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>}
    {view && formula && <div className="sheet-formula-separator" />}
    {formula && <FormulaField {...formula} touchMenu={touchMenu} />}
    {menu && createPortal(<div ref={menuRef} className="sheet-workspace-view-link-menu"
      style={{ left: menu.x, top: menu.y }} onMouseDown={event => event.stopPropagation()}
      onContextMenu={event => event.preventDefault()}
      onKeyDown={event => {
        if (event.key !== 'Escape') return
        event.preventDefault()
        event.stopPropagation()
        closeMenu()
        trigger.current?.focus()
      }}>
      {menu.actions.map(action => <button key={action.label} type="button" disabled={action.disabled} onClick={action.run}>
        {action.label}
      </button>)}
    </div>, document.body)}
  </>
}

/** Keeps the legacy controller's DOM selection and focus hooks in the same Vue tick. */
export function mountSheetFormulaBar(host: HTMLElement) {
  const root = createRoot(host)
  return {
    render(props: SheetFormulaBarProps) {
      flushSync(() => root.render(<SheetFormulaBar {...props} />))
    },
    dispose() { root.unmount() },
  }
}
