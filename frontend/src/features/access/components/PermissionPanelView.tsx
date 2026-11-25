import React, { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { fetchAccountUserOptions, type AccountUserOption } from '@/api/accountUsers'
import './permissionPanelView.css'

export interface AccessCandidate { key: string; label: string; username?: string; userId?: number }
export interface AccessMember { key: string; label: string; hint?: string; fixed?: boolean; inherited?: boolean }
export interface PermissionFunctionRow {
  id: string
  label: string
  description: string
  members: AccessMember[]
  shared: AccessCandidate[]
  candidatesOnly?: boolean
  placeholder?: string
}

interface PermissionPanelProps {
  rows: PermissionFunctionRow[]
  disabled?: boolean
  onAdd: (row: string, candidate: AccessCandidate) => void
  onRemove: (row: string, key: string) => void
}

export function PermissionPanelView({ rows, disabled, onAdd, onRemove }: PermissionPanelProps) {
  return <div className="permission-panel-view">
    {rows.map(row => <PermissionRow key={row.id} row={row} disabled={disabled} onAdd={onAdd} onRemove={onRemove} />)}
  </div>
}

function PermissionRow({ row, disabled, onAdd, onRemove }: Omit<PermissionPanelProps, 'rows'> & { row: PermissionFunctionRow }) {
  const labelId = useId()
  return <section className="permission-panel-row" aria-labelledby={labelId}>
    <div className="permission-panel-label"><strong id={labelId}>{row.label}</strong><span>{row.description}</span></div>
    <div className="permission-panel-members">
      {row.members.map(member => <span key={member.key}
        className={`permission-panel-member${member.inherited ? ' inherited' : ''}`} title={member.hint}>
        {member.label}{member.hint && <small>{member.hint}</small>}
        {!member.fixed && !disabled && <button type="button" aria-label={`移除${row.label}权限：${member.label}`}
          onClick={() => onRemove(row.id, member.key)}>×</button>}
      </span>)}
      <MemberPicker row={row} disabled={disabled} onAdd={candidate => onAdd(row.id, candidate)} />
    </div>
  </section>
}

function MemberPicker({ row, disabled, onAdd }: {
  row: PermissionFunctionRow; disabled?: boolean; onAdd: (candidate: AccessCandidate) => void
}) {
  const listId = useId()
  const input = useRef<HTMLInputElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [result, setResult] = useState<{ query: string; users: AccountUserOption[] }>()
  const [active, setActive] = useState(-1)
  const query = text.trim()
  const expanded = open && !disabled
  const placeholder = row.placeholder || '添加成员'
  const optionId = (index: number) => `${listId}-${index}`

  useEffect(() => {
    if (!expanded || row.candidatesOnly) return
    let live = true
    const timer = setTimeout(() => {
      void fetchAccountUserOptions(query).then(({ users }) => {
        if (live) setResult({ query, users })
      }).catch(() => { if (live) setResult({ query, users: [] }) })
    }, query ? 180 : 0)
    return () => { live = false; clearTimeout(timer) }
  }, [expanded, query, row.candidatesOnly])

  const taken = new Set(row.members.map(member => member.key))
  const shared = row.shared.filter(item => !query || (row.candidatesOnly
    ? [item.label, item.username].some(value => value?.toLocaleLowerCase().includes(query.toLocaleLowerCase()))
    : item.label.includes(query)))
  const users = !row.candidatesOnly && result?.query === query ? result.users.map(user => ({
    key: `user:${user.id}`, userId: user.id, username: user.username,
    label: user.nickname ? `${user.nickname}（${user.username}）` : user.username,
  })) : []
  const options = [...shared, ...users].filter(item => !taken.has(item.key))
  useLayoutEffect(() => {
    const anchor = input.current
    const menu = popup.current
    if (!expanded || !anchor || !menu) return
    function position() {
      if (!anchor || !menu) return
      const bounds = anchor.getBoundingClientRect()
      const above = bounds.top - 14
      const below = window.innerHeight - bounds.bottom - 14
      const height = Math.min(menu.scrollHeight + 2, 130)
      const flip = below < height && above > below
      const available = Math.max(24, flip ? above : below)
      menu.style.maxHeight = `${Math.min(130, available)}px`
      menu.style.left = `${Math.max(8, Math.min(bounds.left, window.innerWidth - menu.offsetWidth - 8))}px`
      menu.style.top = `${flip ? bounds.top - 6 - menu.offsetHeight : bounds.bottom + 6}px`
    }
    position()
    window.addEventListener('resize', position)
    document.addEventListener('scroll', position, true)
    return () => {
      window.removeEventListener('resize', position)
      document.removeEventListener('scroll', position, true)
    }
  }, [expanded, options.length])
  useEffect(() => {
    if (active >= 0) list.current?.children[active]?.scrollIntoView?.({ block: 'nearest' })
  }, [active])

  function close() {
    setOpen(false)
    setText('')
    setResult(undefined)
    setActive(-1)
  }

  function choose(candidate: AccessCandidate) {
    if (!expanded) return
    close()
    onAdd(candidate)
  }

  function navigate(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape' && expanded) {
      event.preventDefault()
      event.stopPropagation()
      close()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      setOpen(true)
      if (options.length) {
        const next = event.key === 'ArrowDown' ? (active + 1) % options.length
          : active <= 0 ? options.length - 1 : active - 1
        setActive(next)
      }
    } else if (event.key === 'Enter' && expanded && options[active]) {
      event.preventDefault()
      choose(options[active])
    } else if (event.key === 'Enter' && expanded && row.candidatesOnly && query && options.length) {
      event.preventDefault()
      const needle = query.toLocaleLowerCase()
      choose(options.find(item => item.label.toLocaleLowerCase() === needle || item.username?.toLocaleLowerCase() === needle) ?? options[0]!)
    }
  }

  return <div className="permission-panel-picker">
    <input ref={input} role="combobox" type="text" value={text} autoComplete="off" placeholder={placeholder}
      aria-label={`${row.label}：${placeholder}`} aria-expanded={expanded} aria-autocomplete="list"
      aria-controls={expanded ? listId : undefined} aria-activedescendant={expanded && options[active] ? optionId(active) : undefined}
      disabled={disabled} onBlur={close} onFocus={() => setOpen(true)} onClick={() => setOpen(true)} onKeyDown={navigate}
      onChange={event => { setText(event.target.value); setOpen(true); setActive(-1) }} />
    {expanded && <div ref={popup} className="permission-panel-options">
      <div ref={list} id={listId} role="listbox" aria-label={`${row.label}权限候选成员`}>
        {options.map((option, index) => <div key={option.key} id={optionId(index)} role="option"
          aria-selected={active === index} onPointerMove={() => setActive(index)}
          onPointerDown={event => event.preventDefault()} onClick={() => choose(option)}>{option.label}</div>)}
      </div>
      {!options.length && <small role="status">{row.candidatesOnly || result?.query === query ? '没有可添加的成员' : '正在查找成员…'}</small>}
    </div>}
  </div>
}
