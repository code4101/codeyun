import React, { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import type { Session } from '@lingnet/apiClient'
import type { PaperChatSnapshot } from './paperChatSession'
import LingnetNewSessionControl from '@/plugins/modules/lingnet/LingnetNewSessionControl'
import { LingnetSessionState } from '@/plugins/modules/lingnet/LingnetSessionState'
import '@lingnet/harnessColors.css'
import styles from './paperSessionPicker.module.css'

const titleOf = (item: Session) => item.name && item.name !== item.id ? item.name : '未命名会话'
const keyOf = (item: Session) => `${item.ai}/${item.id}`

function Chevron() {
  return <svg className={styles.chevron} viewBox="0 0 16 16" aria-hidden="true">
    <path d="m4.5 6.25 3.5 3.5 3.5-3.5" />
  </svg>
}

export function PaperSessionPicker({ state, pick, startNew }: {
  state: PaperChatSnapshot
  pick: (ai: string, id: string) => void
  startNew: (ai: string) => void
}) {
  const id = useId()
  const root = useRef<HTMLDivElement>(null)
  const anchor = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const popupRef = useRef<HTMLDivElement>(null)
  const [sessionsOpen, setSessionsOpen] = useState(false)
  const [position, setPosition] = useState<CSSProperties>({})
  const [query, setQuery] = useState('')
  const [hovered, setHovered] = useState('')
  const [choice, setChoice] = useState(state.selection.ai)
  const selected = state.groups.flatMap(group => group.items)
    .find(item => item.ai === state.selection.ai && item.id === state.selection.id)
  const groups = state.groups.map(group => ({
    ...group, items: group.items.filter(item => titleOf(item).toLowerCase().includes(query.toLowerCase())),
  })).filter(group => group.items.length)
  const options = groups.flatMap(group => group.items)
  const optionIndex = options.findIndex(item => keyOf(item) === hovered)
  useEffect(() => { if (state.selection.ai) setChoice(state.selection.ai) }, [state.selection.ai])

  function close() {
    setSessionsOpen(false)
    setQuery('')
    setHovered('')
  }
  function choose(item: Session) {
    close()
    if (item !== selected) pick(item.ai, item.id)
  }

  useLayoutEffect(() => {
    if (!sessionsOpen) return
    const target = anchor.current
    const element = popupRef.current
    if (!target || !element) return
    function place() {
      const rect = target!.getBoundingClientRect()
      const width = rect.width
      const height = element!.offsetHeight
      const gap = 12
      const center = rect.left + rect.width / 2
      const left = Math.min(Math.max(0, rect.left), window.innerWidth - width)
      const above = rect.top > window.innerHeight - rect.bottom && rect.bottom + height + gap > window.innerHeight
      setPosition({
        width,
        left, top: above ? undefined : rect.bottom + gap,
        bottom: above ? window.innerHeight - rect.top + gap : undefined,
        '--arrow-x': `${center - left}px`, '--arrow-top': above ? 'calc(100% - 4px)' : '-5px',
        '--arrow-angle': above ? '225deg' : '45deg',
      } as CSSProperties)
    }
    function outside(event: PointerEvent | FocusEvent) {
      if (event.target instanceof Node && !root.current?.contains(event.target) && !element!.contains(event.target)) close()
    }
    const observer = new ResizeObserver(place)
    observer.observe(target)
    observer.observe(element)
    place()
    window.addEventListener('resize', place)
    document.addEventListener('scroll', place, true)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', place)
      document.removeEventListener('scroll', place, true)
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
    }
  }, [sessionsOpen])

  function onSearchKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Escape' && sessionsOpen) {
      event.preventDefault()
      event.stopPropagation()
      close()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      setSessionsOpen(true)
      if (!options.length) return
      const direction = event.key === 'ArrowDown' ? 1 : -1
      const index = optionIndex < 0 ? direction === 1 ? 0 : options.length - 1
        : (optionIndex + direction + options.length) % options.length
      setHovered(keyOf(options[index]!))
      requestAnimationFrame(() => document.getElementById(`${id}-session-${index}`)?.scrollIntoView({ block: 'nearest' }))
    } else if (event.key === 'Enter' && sessionsOpen) {
      event.preventDefault()
      const item = options[optionIndex]
      if (item) choose(item)
    }
  }

  return <header className={styles.header}>
    <div ref={root} className={styles.picker}>
      <div ref={anchor} className={styles.anchor} data-open={sessionsOpen}
        onClick={() => { search.current?.focus(); setSessionsOpen(true) }}>
        <input ref={search} role="combobox" aria-label="选择论文对话" aria-autocomplete="list" autoComplete="off"
          aria-expanded={sessionsOpen} aria-controls={sessionsOpen ? `${id}-sessions` : undefined}
          aria-activedescendant={sessionsOpen && optionIndex >= 0 ? `${id}-session-${optionIndex}` : undefined}
          placeholder={selected ? titleOf(selected) : '新会话'} value={sessionsOpen ? query : selected ? titleOf(selected) : ''}
          onKeyDown={onSearchKey}
          onChange={event => { setQuery(event.target.value); setHovered(''); setSessionsOpen(true) }} />
        <Chevron />
      </div>
      <LingnetNewSessionControl choice={choice} backends={state.backends} onOpen={close}
        onSelect={setChoice} onCreate={ai => { close(); startNew(ai) }} />
    </div>
    {sessionsOpen && createPortal(<div ref={popupRef} id={`${id}-sessions`} role="listbox" aria-label="论文对话"
      className={styles.popup} style={position}>
      <div className={styles.sessions}>
      {!options.length && <p className={styles.empty}>{query ? '无匹配数据' : '无数据'}</p>}
      {groups.map(group => <div key={group.key} role="group" aria-label={group.label}>
        <div className={styles.groupLabel}>{group.label}</div>
        {group.items.map(item => {
          const key = keyOf(item)
          return <div key={key} id={`${id}-session-${options.indexOf(item)}`} role="option"
            aria-selected={item === selected} data-active={key === hovered}
            className={`${styles.option} ai-${item.ai}`} title={item.name || item.id}
            onMouseDown={event => event.preventDefault()} onClick={() => choose(item)}>
            <span className={styles.name}>{titleOf(item)}</span><LingnetSessionState item={item} />
          </div>
        })}
      </div>)}
      </div>
    </div>, document.body)}
  </header>
}
