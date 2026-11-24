import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { NavigationIcon } from './NavigationIcon'

export type AccountAction = 'settings' | 'login' | 'contact-author' | 'logout'

interface AccountUser {
  id: number
  username: string
  nickname?: string
  avatar_url?: string | null
}

interface Props {
  user: AccountUser | null
  isAuthenticated: boolean
  collapsed: boolean
  visible: boolean
  routeId: string
  action: (action: AccountAction) => void
}

const colors = ['#4279ca', '#6d63c2', '#26877e', '#b36b43', '#ad5881', '#527caa']

function Avatar({ user }: Pick<Props, 'user'>) {
  const [failed, setFailed] = useState(false)
  const initial = Array.from((user?.nickname || user?.username || '?').trim())[0]?.toLocaleUpperCase() || '?'
  return <span className="sidebar-user-avatar" style={{ background: colors[(user?.id ?? 0) % colors.length] }}>
    {user?.avatar_url && !failed
      ? <img src={user.avatar_url} alt="" onError={() => setFailed(true)} />
      : initial}
  </span>
}

export function SidebarAccount({ user, isAuthenticated, collapsed, visible, routeId, action }: Props) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const name = user?.username || '用户'
  const showMenu = visible && open

  function closeAndFocus() {
    setOpen(false)
    trigger.current?.focus({ preventScroll: true })
  }

  useEffect(() => { setOpen(false) }, [visible, routeId, isAuthenticated, collapsed])
  useLayoutEffect(() => {
    const popup = menu.current
    const anchor = trigger.current?.getBoundingClientRect()
    if (!showMenu || !popup || !anchor) return
    popup.style.left = `${Math.max(4, Math.min(anchor.right + 6, window.innerWidth - popup.offsetWidth - 4))}px`
    popup.style.top = `${Math.max(4, anchor.bottom - popup.offsetHeight)}px`
    popup.querySelector<HTMLButtonElement>('button')?.focus({ preventScroll: true })
  }, [showMenu])

  useEffect(() => {
    if (!showMenu) return
    const dismiss = () => setOpen(false)
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !trigger.current?.contains(event.target) && !menu.current?.contains(event.target)) dismiss()
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('resize', dismiss)
    window.addEventListener('blur', dismiss)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('resize', dismiss)
      window.removeEventListener('blur', dismiss)
    }
  }, [showMenu])

  const choose = (command: AccountAction) => {
    closeAndFocus()
    action(command)
  }
  return <div className={`aside-account${collapsed ? ' collapsed' : ''}`}>
    <button ref={trigger} type="button" className="account-button"
      aria-haspopup="menu" aria-expanded={showMenu} aria-label={isAuthenticated ? `账号：${name}` : '用户菜单'}
      onClick={() => setOpen(value => !value)}>
      {isAuthenticated ? <Avatar key={user?.avatar_url ?? ''} user={user} />
        : <span className="account-avatar"><NavigationIcon icon="user" /></span>}
      {!collapsed && <><span className="account-name">{name}</span><NavigationIcon icon="right" /></>}
    </button>
    {showMenu && createPortal(<div ref={menu} className="navigation-context-menu account-popup" role="menu" aria-label="用户菜单"
      onKeyDown={event => {
        if (event.key === 'Escape' || event.key === 'Tab') {
          if (event.key === 'Escape') event.preventDefault()
          closeAndFocus()
          return
        }
        const items = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role=menuitem]'))
        const current = items.indexOf(document.activeElement as HTMLButtonElement)
        const indices: Partial<Record<string, number>> = { ArrowDown: current + 1, ArrowUp: current - 1, Home: 0, End: items.length - 1 }
        const index = indices[event.key]
        if (index === undefined) return
        event.preventDefault()
        items[(index + items.length) % items.length]?.focus()
      }}>
      {isAuthenticated
        ? <button type="button" role="menuitem" onClick={() => choose('settings')}><NavigationIcon icon="admin" />我的账号</button>
        : <button type="button" role="menuitem" onClick={() => choose('login')}><NavigationIcon icon="user" />登录</button>}
      <button type="button" role="menuitem" onClick={() => choose('contact-author')}><NavigationIcon icon="contact" />联系作者</button>
      {isAuthenticated && <button type="button" role="menuitem" onClick={() => choose('logout')}><NavigationIcon icon="logout" />退出登录</button>}
    </div>, document.body)}
  </div>
}
