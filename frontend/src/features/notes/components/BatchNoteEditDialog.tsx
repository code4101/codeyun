import React, { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { NoteBatchUpdateRequest, NoteBatchUpdateResponse } from '@/api/noteRepository'
import { ensureNoteTypePaletteLoaded, getOrderedNodeTypes, type NoteTypeAssignment } from '../nodeConfig'
import { getNoteTypePaletteState, subscribeNoteTypePalette } from '../noteTypePaletteState'
import { NOTE_PROGRESS_HELP, parseNoteProgress } from '../noteProgress'
import { derivePrimaryCategory, normalizeNoteCategories, NOTE_CATEGORY_UNCATEGORIZED, NOTE_FORM_DEFAULT } from '../noteSemantics'
import { NOTE_WEIGHT_MIN, normalizeNoteWeight } from '../noteWeight'
import { NoteCategorySelector } from './NoteCategorySelector'
import { NoteDialog } from './NoteDialog'
import { NoteFormSelector } from './NoteFormSelector'
import { NoteTypeManagerDialog } from './NoteTypeManagerDialog'

type Field = 'category' | 'form' | 'progress' | 'private' | 'weight'

export function BatchNoteEditDialog({ noteIds, signal, submit, onSaved, onClose }: {
  noteIds: readonly string[]
  signal?: AbortSignal
  submit: (request: NoteBatchUpdateRequest) => Promise<NoteBatchUpdateResponse | null>
  onSaved: (result: NoteBatchUpdateResponse) => void
  onClose: () => void
}) {
  const [fields, setFields] = useState<Set<Field>>(() => new Set())
  const [categories, setCategories] = useState<NoteTypeAssignment[]>([{ key: NOTE_CATEGORY_UNCATEGORIZED, weight: 100 }])
  const [primary, setPrimary] = useState(NOTE_CATEGORY_UNCATEGORIZED)
  const [form, setForm] = useState(NOTE_FORM_DEFAULT)
  const [progress, setProgress] = useState('')
  const [privateLevel, setPrivateLevel] = useState('0')
  const [weightMode, setWeightMode] = useState('set')
  const [weight, setWeight] = useState('0')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [managing, setManaging] = useState(false)
  const pending = useRef(false)
  const alive = useRef(false)
  useSyncExternalStore(subscribeNoteTypePalette, getNoteTypePaletteState)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  function toggle(key: Field, label: string) {
    return <label className="note-batch-toggle"><input type="checkbox" checked={fields.has(key)} onChange={event => {
      const checked = event.currentTarget.checked
      setFields(previous => {
        const next = new Set(previous)
        if (checked) next.add(key); else next.delete(key)
        return next
      })
    }} />{label}</label>
  }

  async function save() {
    if (pending.current || signal?.aborted) return
    if (!noteIds.length) { setError('请先选择节点'); return }
    if (!fields.size) { setError('请至少选择一项要批量修改的属性'); return }
    if (fields.has('progress') && parseNoteProgress(progress).kind === 'invalid') {
      setError('进度表达式无效，乘法请用 *，废弃标记 x 放在末尾。')
      return
    }
    const patch: NoteBatchUpdateRequest['patch'] = {}
    if (fields.has('category')) {
      patch.note_categories = normalizeNoteCategories(categories, primary)
      patch.primary_category = derivePrimaryCategory(patch.note_categories, primary)
    }
    if (fields.has('form')) patch.note_form = form
    if (fields.has('progress')) patch.completion_progress_expr = progress.trim() || null
    if (fields.has('private')) patch.private_level = Math.max(0, Math.trunc(Number(privateLevel) || 0))
    if (fields.has('weight')) patch[weightMode === 'delta' ? 'weight_delta' : 'weight'] = normalizeNoteWeight(Number(weight))
    pending.current = true
    setBusy(true)
    setError('')
    try {
      const result = await submit({ ids: [...noteIds], patch })
      if (!alive.current || signal?.aborted) return
      if (!result) { setError('批量更新失败'); return }
      onSaved(result)
      onClose()
    } catch (reason) {
      if (alive.current && !signal?.aborted) setError(errorMessage(reason))
    } finally {
      pending.current = false
      if (alive.current && !signal?.aborted) setBusy(false)
    }
  }

  return <NoteDialog title="批量编辑" busy={busy} onClose={onClose} actions={<>
    <button type="button" className="note-dialog-button" disabled={busy} onClick={onClose}>取消</button>
    <button type="button" className="note-dialog-button is-primary" disabled={busy} onClick={() => void save()}>
      {busy ? '正在应用…' : '应用修改'}
    </button>
  </>}>
    <p>将修改 {noteIds.length} 个节点</p>
    {error && <p role="alert">{error}</p>}
    <fieldset className="note-batch-fields" disabled={busy}>
      <div>{toggle('category', '分类')}<NoteCategorySelector value={categories} categories={getOrderedNodeTypes()}
        disabled={!fields.has('category')} onOpen={() => { void ensureNoteTypePaletteLoaded(true).catch(() => {}) }}
        onHelp={() => {}} onManage={() => setManaging(true)} onChange={value => {
          const normalized = normalizeNoteCategories(value, primary)
          setCategories(normalized)
          setPrimary(derivePrimaryCategory(normalized, primary))
        }} /></div>
      <div>{toggle('form', '形态')}<NoteFormSelector value={form} disabled={!fields.has('form')} onChange={setForm} /></div>
      <div title={NOTE_PROGRESS_HELP}>{toggle('progress', '进度')}<input aria-label="进度" disabled={!fields.has('progress')}
        value={progress} onChange={event => setProgress(event.target.value)} /></div>
      <div>{toggle('private', '私密')}<input aria-label="私密等级" type="number" min={0} step={1} disabled={!fields.has('private')}
        value={privateLevel} onChange={event => setPrivateLevel(event.target.value)} /></div>
      <div>{toggle('weight', '权重')}<select aria-label="权重修改方式" disabled={!fields.has('weight')} value={weightMode}
        onChange={event => setWeightMode(event.target.value)}><option value="set">设为</option><option value="delta">增减</option></select>
        <input aria-label="权重" type="number" min={NOTE_WEIGHT_MIN} step={1} disabled={!fields.has('weight')}
          value={weight} onChange={event => setWeight(event.target.value)} /></div>
    </fieldset>
    {managing && <NoteTypeManagerDialog onClose={() => setManaging(false)} onSaved={() => setManaging(false)} />}
  </NoteDialog>
}
