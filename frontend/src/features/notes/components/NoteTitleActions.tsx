import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import './noteTitleActions.css'

export interface NoteTitleActionsProps {
  readonly?: boolean
  compact?: boolean
  docHref?: string
  showDocLink?: boolean
  showShare?: boolean
  canShare?: boolean
  showCopy?: boolean
  canCopy?: boolean
  showDelete?: boolean
  canDelete?: boolean
  onShare: () => void
  onCopy: () => void
  onDelete: () => void
}

export function NoteTitleActions({
  readonly = false, compact = false, docHref, showDocLink = true,
  showShare = true, canShare = true, showCopy = true, canCopy = true,
  showDelete = true, canDelete = true, onShare, onCopy, onDelete,
}: NoteTitleActionsProps) {
  const [open, setOpen] = useState<'first' | 'last' | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const menuId = useId()
  const copyAllowed = !readonly && canCopy
  const deleteAllowed = !readonly && canDelete
  const showMenu = compact || showDelete
  const menuDisabled = !compact && !deleteAllowed
  const menuOpen = showMenu && !menuDisabled ? open : null

  useLayoutEffect(() => {
    const menu = popup.current
    const anchor = trigger.current
    if (!menuOpen || !menu || !anchor) return
    const dismiss = () => setOpen(null)
    function position() {
      if (!menu || !anchor || !anchor.getClientRects().length) { dismiss(); return }
      const bounds = anchor.getBoundingClientRect()
      const left = bounds.right - menu.offsetWidth
      const top = bounds.bottom + menu.offsetHeight + 8 <= window.innerHeight
        ? bounds.bottom + 4 : bounds.top - menu.offsetHeight - 4
      menu.style.left = `${Math.max(4, Math.min(left, window.innerWidth - menu.offsetWidth - 4))}px`
      menu.style.top = `${Math.max(4, Math.min(top, window.innerHeight - menu.offsetHeight - 4))}px`
    }
    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !anchor?.contains(event.target) && !menu?.contains(event.target)) dismiss()
    }
    position()
    const items = menu.querySelectorAll<HTMLElement>('[role="menuitem"]')
    items[menuOpen === 'last' ? items.length - 1 : 0]?.focus({ preventScroll: true })
    const observer = new IntersectionObserver(([entry]) => { if (entry && !entry.isIntersecting) dismiss() })
    observer.observe(anchor)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('scroll', position, true)
    window.addEventListener('resize', position)
    window.addEventListener('blur', dismiss)
    return () => {
      observer.disconnect()
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('scroll', position, true)
      window.removeEventListener('resize', position)
      window.removeEventListener('blur', dismiss)
    }
  }, [menuOpen])
  useEffect(() => { if (!showMenu || menuDisabled) setOpen(null) }, [showMenu, menuDisabled])

  function close() {
    setOpen(null)
    trigger.current?.focus({ preventScroll: true })
  }

  function choose(enabled: boolean, action: () => void) {
    if (!enabled) return
    close()
    action()
  }

  return <div className="note-title-actions" onClick={event => event.stopPropagation()}>
    {!compact && showDocLink && docHref && <a className="note-title-action-icon" href={docHref} target="_blank"
      rel="noopener noreferrer" title="打开文档" aria-label="打开文档"><ActionIcon icon="document" /></a>}
    {!compact && showShare && <button type="button" className="note-title-action-icon" title="设置权限" aria-label="设置权限"
      disabled={!canShare} onClick={onShare}><ActionIcon icon="share" /></button>}
    {!compact && showCopy && <button type="button" className="note-title-action-icon" title="复制节点" aria-label="复制节点"
      disabled={!copyAllowed} onClick={onCopy}><ActionIcon icon="copy" /></button>}
    {showMenu && <button ref={trigger} type="button" className="note-title-action-icon" title="更多操作" aria-label="更多操作"
      aria-haspopup="menu" aria-expanded={Boolean(menuOpen)} aria-controls={menuOpen ? menuId : undefined} disabled={menuDisabled}
      onClick={() => setOpen(value => value ? null : 'first')} onKeyDown={event => {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
        event.preventDefault()
        setOpen(event.key === 'ArrowUp' ? 'last' : 'first')
      }}><ActionIcon icon="more" /></button>}
    {menuOpen && createPortal(<div ref={popup} className="note-title-action-menu" id={menuId} role="menu" aria-label="更多操作"
      onBlur={event => {
        if (event.relatedTarget !== trigger.current && !event.currentTarget.contains(event.relatedTarget)) setOpen(null)
      }} onKeyDown={event => {
        if (event.key === 'Escape' || event.key === 'Tab') {
          if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation() }
          close()
          return
        }
        const items = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]')]
        const current = items.indexOf(document.activeElement as HTMLElement)
        const index = { ArrowDown: current + 1, ArrowUp: current - 1, Home: 0, End: items.length - 1 }[event.key]
        if (index === undefined || !items.length) return
        event.preventDefault()
        items[(index + items.length) % items.length]?.focus()
      }}>
      {compact && showDocLink && docHref && <a role="menuitem" tabIndex={-1} href={docHref} target="_blank" rel="noopener noreferrer"
        onClick={close}><ActionIcon icon="document" />打开文档</a>}
      {compact && showShare && <button type="button" role="menuitem" tabIndex={-1} aria-disabled={!canShare || undefined}
        onClick={() => choose(canShare, onShare)}><ActionIcon icon="share" />设置权限</button>}
      {compact && showCopy && <button type="button" role="menuitem" tabIndex={-1} aria-disabled={!copyAllowed || undefined}
        onClick={() => choose(copyAllowed, onCopy)}><ActionIcon icon="copy" />复制节点</button>}
      {compact && showDelete && (showDocLink && docHref || showShare || showCopy) && <hr role="separator" />}
      {showDelete && <button type="button" role="menuitem" tabIndex={-1} aria-disabled={!deleteAllowed || undefined}
        onClick={() => choose(deleteAllowed, onDelete)}><ActionIcon icon="delete" />删除节点</button>}
    </div>, document.body)}
  </div>
}

const iconPaths = {
  document: 'M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6',
  share: 'M8 11l8-5m-8 7 8 5M8 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm14-7a3 3 0 1 1-6 0 3 3 0 0 1 6 0Zm0 14a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
  copy: 'M8 8h12v13H8zM16 8V3H4v13h4',
  delete: 'M4 6h16M9 6V3h6v3m3 0-1 15H7L6 6m4 4v7m4-7v7',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
}

function ActionIcon({ icon }: { icon: keyof typeof iconPaths }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={icon === 'more' ? 3 : 1.6}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={iconPaths[icon]} /></svg>
}
