import React, { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { LingnetApi, OutboxItem, QueuedComment } from '@lingnet/apiClient'
import { shortcutModifier } from '@lingnet/keyboardPlatform'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'
import { LingnetCommentTagInput } from './LingnetCommentTagInput'
import './lingnetQueuedComments.css'

export type QueuedCommentsApi = Pick<LingnetApi, 'feedbackTags' | 'commentQueued' | 'updateQueuedComment' | 'deleteQueuedComment'>
const defaultTag = '评论'
const blank = (comment?: QueuedComment) => ({ id: comment?.id, remark: comment?.remark ?? '', tag: comment?.tag || defaultTag })

export default function LingnetQueuedComments({ item, api, signal, active, readonly, openRequest, changed, errorMessage }: {
  item: OutboxItem; api: QueuedCommentsApi; signal: AbortSignal
  active: boolean; readonly: boolean; openRequest: number
  changed(): void; errorMessage(error: unknown): string
}) {
  const id = useId()
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const cursor = useRef(0)
  const writing = useRef(false)
  const mounted = useRef(false)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [tags, setTags] = useState([defaultTag])
  const [draft, setDraft] = useState(() => blank())
  const allowed = active && !readonly && !signal.aborted
  const visible = open && allowed
  const count = item.comments?.length ?? 0

  useConversationPopover(visible, anchor, surface, 'top-end', arrow)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    if (!allowed) setOpen(false)
    if (!openRequest || cursor.current === openRequest) return
    cursor.current = openRequest
    if (allowed) show()
  }, [allowed, openRequest])
  useEffect(() => {
    if (!visible) return
    let current = true
    void api.feedbackTags().then(values => { if (current && !signal.aborted) setTags(values) }).catch(() => {})
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !surface.current?.contains(event.target) && !anchor.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => {
      current = false
      document.removeEventListener('pointerdown', outside)
    }
  }, [api, signal, visible])

  function show() {
    if (!allowed) return
    setDraft(blank())
    setError('')
    setOpen(true)
  }

  function closeEditor() {
    if (writing.current) return
    setError('')
    if (draft.id) setDraft(blank())
    else {
      setOpen(false)
      if (count) anchor.current?.focus({ preventScroll: true })
    }
  }

  async function mutate(action: () => Promise<unknown>, clearDraft: boolean) {
    if (!allowed || writing.current) return
    writing.current = true
    setBusy(true)
    setError('')
    try {
      await action()
      if (!mounted.current || signal.aborted) return
      if (clearDraft) setDraft(blank())
      changed()
    } catch (failure) {
      if (mounted.current && !signal.aborted) setError(errorMessage(failure))
    } finally {
      writing.current = false
      if (mounted.current && !signal.aborted) setBusy(false)
    }
  }

  function save() {
    const remark = draft.remark.trim(), tag = draft.tag.trim() || defaultTag
    if (!draft.id && !remark) return
    const { ai, session_id: session, id } = item
    const comment = draft.id
    void mutate(() => comment ? api.updateQueuedComment(ai, session, id, comment, remark, tag)
      : api.commentQueued(ai, session, id, remark, tag), true)
  }

  if (!allowed) return null
  return <>
    <button ref={anchor} type="button"
      className={`lingnet-queued-comment-button${count ? ' has' : visible ? '' : ' ghost'}`}
      aria-expanded={visible} aria-controls={visible ? id : undefined} aria-hidden={!count && !visible}
      tabIndex={!count && !visible ? -1 : undefined}
      title="评论这条：还没发出也能先写，发出去后自动挂到会话里这条提问上"
      onClick={() => { if (visible) setOpen(false); else show() }}>评{count || ''}</button>
    {visible && createPortal(<div ref={surface} className="lingnet-queued-comment-popover" id={id} role="tooltip"
      onContextMenu={event => event.stopPropagation()}>
      {item.comments?.filter(comment => comment.id !== draft.id).map(comment => <div key={comment.id} className="line">
        <button type="button" className="summary" title={comment.remark} disabled={busy}
          onClick={() => { setDraft(blank(comment)); setError('') }}>
          <span className="tag">{comment.tag || defaultTag}</span>{comment.remark}
        </button>
        <button type="button" className="del" title="删除这条评论" aria-label="删除这条评论" disabled={busy}
          onClick={() => void mutate(() => api.deleteQueuedComment(item.ai, item.session_id, item.id, comment.id), false)}>✕</button>
      </div>)}
      <form className="editor" onSubmit={event => { event.preventDefault(); save() }} onKeyDown={event => {
        if (event.nativeEvent.isComposing) return
        if (event.key === 'Escape') {
          event.preventDefault()
          event.stopPropagation()
          closeEditor()
        } else if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
          event.preventDefault()
          save()
        }
      }}>
        <LingnetCommentTagInput key={draft.id} tags={tags} value={draft.tag} disabled={busy}
          change={tag => setDraft({ ...draft, tag })} />
        <textarea aria-label="评论" placeholder={`评论（${shortcutModifier}+Enter 保存）`} rows={3} readOnly={busy}
          value={draft.remark} onChange={event => setDraft({ ...draft, remark: event.currentTarget.value })} />
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button type="button" disabled={busy} onClick={closeEditor}>收起</button>
          <button type="submit" disabled={busy}>保存</button>
        </div>
      </form>
      <span className="lingnet-composer-arrow" aria-hidden="true" ref={arrow} />
    </div>, conversationPopoverTarget(anchor.current))}
  </>
}
