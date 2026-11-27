import React, { useEffect, useId, useRef, useState } from 'react'
import { shortcutModifier } from '@lingnet/keyboardPlatform'
import type { FeedbackCategory, FeedbackInput } from '@lingnet/workspaceApi'
import { errorMessage } from '@/api/httpErrors'
import styles from './lingnetCollection.module.css'
import type { LingnetHostApi } from './lingnetHostApi'
import { LingnetCommentTagInput } from './LingnetCommentTagInput'

export function CollectionEditor({ api, signal, remark, draft, update: setDraft, categories, busy, save, close, compact = false }: {
  api: Pick<LingnetHostApi, 'feedbackTags' | 'addFeedbackCategory'>
  signal: AbortSignal
  remark: boolean
  draft: FeedbackInput
  update: (change: (draft: FeedbackInput) => FeedbackInput) => void
  categories: FeedbackCategory[]
  busy: boolean
  save: (draft: FeedbackInput) => void
  close: () => void
  compact?: boolean
}) {
  const [tags, setTags] = useState(['评论'])
  const [label, setLabel] = useState<string>()
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState('')
  const categoryInput = useRef<HTMLInputElement>(null)
  const tagList = useId()

  useEffect(() => {
    if (!remark) return
    let live = true
    void api.feedbackTags().then(next => { if (live && !signal.aborted) setTags(next) }).catch(() => {})
    return () => { live = false }
  }, [api, signal, remark])

  async function addCategory(input: HTMLInputElement) {
    if (categoryInput.current !== input || input.dataset.submitting) return
    const value = input.value.trim()
    input.dataset.submitting = 'true'
    setLabel(undefined)
    if (!value) return
    setAdding(true)
    setError('')
    try {
      const created = await api.addFeedbackCategory(value)
      setDraft(old => old.categories.includes(created.key) ? old : { ...old, categories: [...old.categories, created.key] })
    } catch (failure) {
      if (!signal.aborted) setError(errorMessage(failure))
    } finally {
      if (!signal.aborted) setAdding(false)
    }
  }

  const tag = draft.tag ?? ''
  const cut = Math.max(tag.lastIndexOf(','), tag.lastIndexOf('，'), tag.lastIndexOf('、'))
  const prefix = tag.slice(0, cut + 1)
  const used = new Set(prefix.split(/[,，、]/).map(value => value.trim()))
  const disabled = busy || adding

  return <form className={compact ? `${styles.editor} ${styles.compactEditor}` : styles.editor} aria-label="修改评论" onSubmit={event => {
    event.preventDefault()
    if (!disabled) save(draft)
  }} onKeyDown={event => {
    if (event.nativeEvent.isComposing || disabled) return
    if (event.key === 'Escape') { event.preventDefault(); close() }
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); save(draft) }
  }}>
    {(draft.comment_type || draft.feedback_scope) && <div className={compact ? styles.scopeChoice : styles.chips} aria-label="问题范围">
      <button type="button" disabled={disabled} aria-pressed={draft.feedback_scope !== 'personal'}
        onClick={() => setDraft(old => ({ ...old, feedback_scope: 'general' }))}>通用问题</button>
      <button type="button" disabled={disabled} aria-pressed={draft.feedback_scope === 'personal'}
        onClick={() => setDraft(old => ({ ...old, feedback_scope: 'personal' }))}>个人偏好未对齐</button>
    </div>}
    {remark ? <>
      {compact ? <LingnetCommentTagInput tags={tags} value={tag} disabled={disabled}
        change={value => setDraft(old => ({ ...old, tag: value }))} /> : <>
        <input aria-label="标签" placeholder="标签" list={tagList} maxLength={40} value={tag} disabled={disabled}
          onChange={event => setDraft(old => ({ ...old, tag: event.target.value }))} />
        <datalist id={tagList}>{tags.filter(value => !used.has(value)).map(value => <option key={value} value={prefix + value} />)}</datalist>
      </>}
      <textarea rows={3} aria-label="评论" placeholder={`评论（${shortcutModifier}+Enter 保存）`} value={draft.remark}
        disabled={disabled} onChange={event => setDraft(old => ({ ...old, remark: event.target.value }))} />
    </> : <>
      <div className={styles.chips}>
        {categories.filter(category => !category.archived || draft.categories.includes(category.key)).map(category => <button
          key={category.key} type="button" disabled={disabled} title={category.description}
          aria-pressed={draft.categories.includes(category.key)} onClick={() => setDraft(old => ({ ...old,
            categories: old.categories.includes(category.key) ? old.categories.filter(key => key !== category.key) : [...old.categories, category.key],
          }))}>{category.label}</button>)}
        {label !== undefined ? <input ref={categoryInput} maxLength={40} autoFocus value={label} aria-label="新类别"
          placeholder="新类别，回车添加" onChange={event => setLabel(event.target.value)}
          onBlur={event => void addCategory(event.currentTarget)} onKeyDown={event => {
            if (event.nativeEvent.isComposing) return
            if (event.key === 'Enter') { event.preventDefault(); event.stopPropagation(); void addCategory(event.currentTarget) }
            if (event.key === 'Escape') {
              event.preventDefault(); event.stopPropagation(); event.currentTarget.dataset.submitting = 'true'; setLabel(undefined)
            }
          }} /> : <button type="button" disabled={disabled} aria-label="新类别" onClick={() => setLabel('')}>＋</button>}
      </div>
      <textarea rows={1} aria-label="哪里不好" placeholder="哪里不好" value={draft.comment} disabled={disabled}
        onChange={event => setDraft(old => ({ ...old, comment: event.target.value }))} />
      <textarea rows={1} aria-label="应该怎么做" placeholder="应该怎么做" value={draft.expected} disabled={disabled}
        onChange={event => setDraft(old => ({ ...old, expected: event.target.value }))} />
    </>}
    {error && <p role="alert">{error}</p>}
    <div className={styles.actions}>
      <button type="button" disabled={disabled} onClick={close}>收起</button>
      <button type="submit" disabled={disabled}>保存</button>
    </div>
  </form>
}
