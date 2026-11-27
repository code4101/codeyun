import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import type { SessionFeedback } from '@lingnet/chat/feedbackState'
import type { FeedbackCategory, FeedbackInput, FeedbackRecord } from '@lingnet/workspaceApi'
import { CollectionEditor } from './LingnetCollectionEditor'
import type { LingnetHostApi } from './lingnetHostApi'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'
import './lingnetMessageFeedback.css'

type Scope = 'general' | 'personal'
const defaultTag = '评论'
const paths = {
  comment: 'M4 5h16v11H9l-5 4z',
  star: 'M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z',
  issue: 'M5 21V4m0 0c5-4 9 4 14 0v10c-5 4-9-4-14 0',
  dislike: 'M16 4H7L4 13v2h7l-1 5c0 2 3 2 4 0l3-7V4zm1 0h4v10h-4',
}

function emptyDraft(record?: FeedbackRecord): FeedbackInput {
  return {
    rating: record?.rating ?? '', categories: [...(record?.categories ?? [])],
    comment: record?.comment ?? '', expected: record?.expected ?? '', remark: record?.remark ?? '',
    tag: record?.tag || defaultTag, comment_type: record?.comment_type, feedback_scope: record?.feedback_scope,
  }
}

interface Props {
  api: Pick<LingnetHostApi, 'feedbackTags' | 'addFeedbackCategory'>
  signal: AbortSignal
  active: boolean; enabled: boolean; align?: 'start' | 'end'; role?: 'user' | 'assistant'
  records: FeedbackRecord[]; categories: FeedbackCategory[]; starred: boolean
  save(draft: FeedbackInput, id?: string): Promise<void>
  remove(id: string): Promise<void>
  toggleStar(): Promise<void>
  errorMessage(error: unknown): string
  before?: ReactNode
  after?: ReactNode
}

const emptySubscribe = () => () => {}
const noRecords: FeedbackRecord[] = []
const noCategories: FeedbackCategory[] = []

/** Subscribe to the message's feedback directly from React, including in an embedded conversation. */
export default function MessageFeedbackHost({ state, mid, getMessageId, isActive, active, api, signal, role, before, after, errorMessage }: {
  state: SessionFeedback | null
  mid?: string
  getMessageId: () => string | undefined
  isActive: () => boolean
  active: boolean
  api: Pick<Props['api'], 'feedbackTags'>
  signal: AbortSignal
  role: 'user' | 'assistant'
  errorMessage: Props['errorMessage']
  before?: ReactNode
  after?: ReactNode
}) {
  const subscribe = state?.subscribe ?? emptySubscribe
  const generation = useSyncExternalStore(subscribe, () => state?.getSnapshot().generation)
  const records = useSyncExternalStore(subscribe, () => (mid && state?.getSnapshot().records.get(mid)) || noRecords)
  const starred = useSyncExternalStore(subscribe, () => !!(mid && state?.getSnapshot().starred.has(mid)))
  const categories = useSyncExternalStore(state?.categories.subscribe ?? emptySubscribe, () => state?.categories.getSnapshot() ?? noCategories)
  const sessionId = state?.getSnapshot().sessionId

  function target() {
    if (!state || !mid || !sessionId || !isActive() || signal.aborted
      || state.getSnapshot().generation !== generation || getMessageId() !== mid) throw new Error('当前消息不可编辑')
    return { state, mid }
  }
  return <LingnetMessageFeedback key={JSON.stringify([generation, mid, role])} signal={signal} active={active} enabled={!!(mid && sessionId)}
    api={{ feedbackTags: api.feedbackTags, addFeedbackCategory: async label => target().state.categories.add(label) }}
    role={role} align={role === 'user' ? 'end' : 'start'} before={before} after={after}
    records={records} starred={starred} categories={categories} errorMessage={errorMessage}
    save={async (input, id) => { const message = target(); await message.state.save(message.mid, input, id) }}
    remove={async id => { const message = target(); await message.state.remove(message.mid, id) }}
    toggleStar={async () => { const message = target(); await message.state.toggleStar(message.mid) }} />
}

function LingnetMessageFeedback(props: Props) {
  const { active, enabled, align, role, records, categories, signal, starred } = props
  const [editing, setEditing] = useState<string>()
  const [draft, setDraft] = useState(() => emptyDraft())
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [scopeOpen, setScopeOpen] = useState(false)
  const live = useRef(false)
  const writing = useRef(false)
  const quickButton = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const holdOrigin = useRef({ x: 0, y: 0 })
  const hold = useRef<number | undefined>(undefined)
  const suppressClick = useRef(false)
  const focusMenu = useRef(false)
  const canWrite = enabled && active && !signal.aborted
  const menuShown = canWrite && scopeOpen
  const quickType = role === 'user' ? 'issue' : 'dislike'
  const quickLabel = role === 'user' ? '标记问题' : '点踩'
  const quick = records.find(record => record.comment_type === quickType)
  const labels = new Map(categories.map(category => [category.key, category.label]))
  const lineOf = (record: FeedbackRecord) => record.remark
    || [...record.categories.map(key => labels.get(key) ?? key), record.comment].filter(Boolean).join(' · ')

  useConversationPopover(menuShown, quickButton, menu, 'top', arrow)
  useLayoutEffect(() => {
    live.current = true
    return () => { live.current = false; clearTimeout(hold.current) }
  }, [])
  useEffect(() => {
    if (canWrite) return
    closeScope()
    suppressClick.current = false
  }, [canWrite])
  useLayoutEffect(() => {
    if (menuShown && focusMenu.current) menu.current?.querySelector('button')?.focus({ preventScroll: true })
    focusMenu.current = false
  }, [menuShown])
  useEffect(() => {
    if (!menuShown) return
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !quickButton.current?.contains(event.target) && !menu.current?.contains(event.target)) closeScope()
    }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') closeScope(true) }
    const blur = () => closeScope()
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    window.addEventListener('blur', blur)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
      window.removeEventListener('blur', blur)
    }
  }, [menuShown])

  function cancelHold() { clearTimeout(hold.current); hold.current = undefined }
  function closeScope(restoreFocus = false) {
    cancelHold()
    setScopeOpen(false)
    if (restoreFocus) quickButton.current?.focus({ preventScroll: true })
  }
  function showScope(focus = false) {
    if (!canWrite || writing.current) return
    cancelHold()
    if (focus && scopeOpen) menu.current?.querySelector('button')?.focus({ preventScroll: true })
    else focusMenu.current = focus
    setScopeOpen(true)
  }
  function startHold(event: React.PointerEvent) {
    if (event.button !== 0 || !canWrite || writing.current) return
    cancelHold()
    suppressClick.current = false
    holdOrigin.current = { x: event.clientX, y: event.clientY }
    hold.current = window.setTimeout(() => { suppressClick.current = true; showScope() }, 450)
  }
  async function submit(action: () => Promise<void>, done?: () => void) {
    if (!canWrite || writing.current) return
    writing.current = true
    setBusy(true)
    setError('')
    try {
      await action()
      if (live.current && !signal.aborted) done?.()
    } catch (failure) {
      if (live.current && !signal.aborted) setError(props.errorMessage(failure))
    } finally {
      writing.current = false
      if (live.current && !signal.aborted) setBusy(false)
    }
  }
  function chooseScope(scope: Scope) {
    closeScope(true)
    const input: FeedbackInput = {
      ...emptyDraft(), rating: role === 'user' ? '' : 'down', comment_type: quickType,
      tag: role === 'user' ? '问题线索' : '回复不满意', ...quick, feedback_scope: scope,
    }
    void submit(() => props.save(input, quick?.id), () => {
      if (quick && editing === quick.id) setDraft(value => ({ ...value, feedback_scope: scope }))
    })
  }
  function clickQuick() {
    cancelHold()
    if (suppressClick.current) { suppressClick.current = false; return }
    if (!quick) { chooseScope('general'); return }
    closeScope()
    if (quick.remark || quick.comment || quick.expected || quick.categories.length || quick.derived.length) {
      void submit(() => props.save({ ...quick, comment_type: '', rating: '' }, quick.id), () => {
        if (editing === quick.id) setDraft(value => ({ ...value, comment_type: '', rating: '' }))
      })
    } else void submit(() => props.remove(quick.id), () => { if (editing === quick.id) setEditing(undefined) })
  }
  function open(record?: FeedbackRecord) {
    if (!canWrite || writing.current) return
    setError('')
    setDraft(emptyDraft(record))
    setEditing(record?.id ?? 'new')
  }
  function closeEditor() { setEditing(undefined); setError('') }
  function saveDraft(value: FeedbackInput) {
    const record = records.find(item => item.id === editing)
    if (!record && !value.remark.trim()) { closeEditor(); return }
    void submit(() => props.save({ ...value, tag: value.tag?.trim() || defaultTag }, record?.id), closeEditor)
  }
  const openEditor = canWrite && !!editing
  const classes = ['feedback lingnet-message-feedback', align === 'end' ? 'end' : 'start',
    (openEditor || menuShown || error) && 'open'].filter(Boolean).join(' ')

  return <div className={classes}>
    <div className="bar">
      <span className="lingnet-feedback-slot">{props.before}</span>
      {canWrite && <>
        <button type="button" className={`icon${openEditor || records.some(record => lineOf(record)) ? ' on' : ''}`}
          title="写一条评论" aria-label="写一条评论" disabled={busy}
          onClick={() => editing ? closeEditor() : open(quick && !lineOf(quick) ? quick : undefined)}><Icon name="comment" /></button>
        <button type="button" className={`icon star${starred ? ' on' : ''}`} title={starred ? '取消收藏' : '收藏'}
          aria-label={starred ? '取消收藏' : '收藏'} disabled={busy} onClick={() => void submit(props.toggleStar)}><Icon name="star" /></button>
        {role && <button type="button" className={['icon quick', role === 'user' && 'issue', quick && 'on',
          quick?.feedback_scope === 'personal' && 'personal'].filter(Boolean).join(' ')} ref={quickButton}
          disabled={busy} aria-pressed={!!quick} aria-label={quick ? `取消${quickLabel}` : quickLabel}
          aria-haspopup="menu" aria-expanded={menuShown}
          title={`${quick?.feedback_scope === 'personal' ? '个人偏好未对齐' : '短按标记通用问题'}；长按选择问题范围`}
          onTouchStart={event => event.stopPropagation()} onPointerDown={startHold} onPointerMove={event => {
            if (Math.hypot(event.clientX - holdOrigin.current.x, event.clientY - holdOrigin.current.y) > 8) cancelHold()
          }} onPointerUp={cancelHold} onPointerCancel={cancelHold} onPointerLeave={cancelHold}
          onClick={clickQuick} onContextMenu={event => { event.preventDefault(); event.stopPropagation(); showScope() }}
          onKeyDown={event => {
            if (event.key === 'ArrowDown') { event.preventDefault(); showScope(true) }
            else if (event.key === 'Enter' || event.key === ' ') suppressClick.current = false
          }}><Icon name={quickType} /></button>}
      </>}
      <span className="lingnet-feedback-slot">{props.after}</span>
    </div>
    {menuShown && createPortal(<div className="lingnet-feedback-popover" ref={menu}>
      <div className="scope-menu" role="menu" aria-label="问题范围" onKeyDown={event => {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
        event.preventDefault()
        const buttons = [...event.currentTarget.querySelectorAll('button')]
        buttons.find(button => button !== document.activeElement)?.focus({ preventScroll: true })
      }}>
        <button type="button" role="menuitemradio" aria-checked={!!quick && quick.feedback_scope !== 'personal'}
          onClick={() => chooseScope('general')}>通用问题<span>可推广的错误或处理问题</span></button>
        <button type="button" role="menuitemradio" aria-checked={quick?.feedback_scope === 'personal'}
          onClick={() => chooseScope('personal')}>个人偏好未对齐<span>表达、风格等个人喜好</span></button>
      </div>
      <span className="lingnet-feedback-arrow" aria-hidden="true" ref={arrow} />
    </div>, conversationPopoverTarget(quickButton.current))}
    {records.map(record => {
      const line = lineOf(record)
      return line && (!openEditor || record.id !== editing) && <div className="line" key={record.id}>
        <button type="button" className="summary" title={line} onClick={() => open(record)} disabled={!canWrite || busy}>
          {record.remark && <span className="tag">{record.tag || defaultTag}</span>}{line}
        </button>
        {canWrite && <button type="button" className="del" title="删除这条评论" aria-label="删除这条评论"
          disabled={busy} onClick={() => void submit(() => props.remove(record.id))}>✕</button>}
      </div>
    })}
    {openEditor && <CollectionEditor key={editing} api={props.api} signal={signal} remark compact draft={draft}
      update={setDraft} busy={busy} save={saveDraft} close={closeEditor} categories={categories} />}
    {error && active && <p className="feedback-error" role="alert">{error}</p>}
  </div>
}

function Icon({ name }: { name: keyof typeof paths }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d={paths[name]} /></svg>
}
