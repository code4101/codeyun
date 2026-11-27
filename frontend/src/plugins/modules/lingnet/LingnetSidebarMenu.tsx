import React, { useEffect, useRef, useState } from 'react'
import type { SidebarMenuContent, SidebarMenuTarget, SidebarSubmenu } from '@lingnet/sidebarMenu'
import '@lingnet/sidebarHiddenMenu.css'
import { LingnetContextMenu } from './LingnetContextMenu'
import { useConversationPopover } from './useConversationPopover'
import './lingnetSidebarMenu.css'

export default function LingnetSidebarMenu({ target, content, close, choose, toggle }: {
  target: SidebarMenuTarget; content: SidebarMenuContent
  close(): void; choose(command: string): void; toggle(id: string, visible: boolean): void
}) {
  const [branch, setBranch] = useState('')
  return <LingnetContextMenu target={target} label={content.label} close={close}
    className="sessions-context-menu" allowTab={!!content.hidden?.length}>
    {invoke => <>
      {content.entries.map(item => 'command' in item ? <React.Fragment key={item.command}>
        {item.divided && <li role="separator" />}
        <li role="none"><button type="button" role="menuitem" tabIndex={-1} disabled={item.disabled} title={item.title}
          onClick={() => { choose(item.command); invoke() }}>{item.label}</button></li>
      </React.Fragment> : <Branch key={item.label} item={item} open={branch === item.label}
        show={() => setBranch(item.label)}
        hide={() => setBranch(current => current === item.label ? '' : current)}
        choose={command => { choose(command); invoke() }} />)}
      {!!content.hidden?.length && <>
        <li role="separator" />
        <li className="menu-section" role="presentation">勾选展示以下隐藏分组</li>
        <li className="hidden-folder-tree" role="none">
          <ul>{content.hidden.map(section => <li key={section.owner} className="hidden-folder-user">
            <span className="hidden-folder-owner">{section.label}</span>
            <ul className="hidden-folder-children">{section.folders.map(folder => <li key={folder.id}>
              <label className="hidden-folder-option">
                <input type="checkbox" checked={folder.checked} onChange={event => toggle(folder.id, event.currentTarget.checked)} />
                <span>{folder.name}</span>
              </label>
            </li>)}</ul>
          </li>)}</ul>
        </li>
      </>}
    </>}
  </LingnetContextMenu>
}

function Branch({ item, open, show, hide, choose }: {
  item: SidebarSubmenu; open: boolean; show(): void; hide(): void; choose(command: string): void
}) {
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const focus = useRef(false)
  useConversationPopover(open, anchor, surface, 'right-start', undefined, 'fixed')
  useEffect(() => () => clearTimeout(timer.current), [])
  useEffect(() => {
    if (open && focus.current) {
      surface.current?.querySelector('button')?.focus()
      focus.current = false
    }
  }, [open])

  function schedule(action: () => void, wait: number) {
    clearTimeout(timer.current)
    timer.current = window.setTimeout(action, wait)
  }
  function openFromKeyboard() {
    clearTimeout(timer.current)
    if (open) surface.current?.querySelector('button')?.focus()
    else { focus.current = true; show() }
  }
  function closeToAnchor() {
    clearTimeout(timer.current)
    hide()
    anchor.current?.focus()
  }

  return <li role="none" onPointerEnter={event => { if (event.pointerType !== 'touch') schedule(show, 80) }}
    onPointerLeave={event => {
      if (event.pointerType !== 'touch' && !surface.current?.contains(document.activeElement)) schedule(hide, 120)
    }}>
    <button ref={anchor} type="button" role="menuitem" tabIndex={-1} className="sidebar-branch"
      aria-haspopup="menu" aria-expanded={open} onClick={event => {
        clearTimeout(timer.current)
        if (event.detail === 0) openFromKeyboard()
        else if (open) hide()
        else show()
      }} onKeyDown={event => {
        if (open && (event.key === 'Escape' || event.key === 'ArrowLeft')) {
          event.preventDefault()
          event.stopPropagation()
          closeToAnchor()
          return
        }
        if (event.key !== 'ArrowRight') return
        event.preventDefault()
        event.stopPropagation()
        openFromKeyboard()
      }}>{item.label}<svg viewBox="0 0 12 12" aria-hidden="true"><path d="m4.5 2.5 3.5 3.5-3.5 3.5" /></svg></button>
    {open && <div ref={surface} className="sidebar-submenu">
      <div className="sidebar-submenu-options" role="menu" aria-label={item.label}
      onKeyDown={event => {
        if (event.key === 'Escape' || event.key === 'ArrowLeft') {
          event.preventDefault()
          event.stopPropagation()
          closeToAnchor()
          return
        }
        if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
        event.preventDefault()
        event.stopPropagation()
        const buttons = [...event.currentTarget.querySelectorAll('button')]
        const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
          : (current + (event.key === 'ArrowUp' ? buttons.length - 1 : 1)) % buttons.length
        buttons[next]?.focus()
      }}>
      {item.items.map((row, index) => <React.Fragment key={row.value}>
        {row.group && row.group !== item.items[index - 1]?.group && <div className="sidebar-submenu-group" role="presentation">{row.group}</div>}
        <button type="button" role="menuitemradio" tabIndex={-1} aria-checked={item.selected.includes(row.value)}
          onClick={() => choose(row.value)}>
          <span className="sidebar-submenu-check" aria-hidden="true">{item.selected.includes(row.value) ? '✓' : ''}</span>{row.label}
        </button>
      </React.Fragment>)}
      </div>
    </div>}
  </li>
}
