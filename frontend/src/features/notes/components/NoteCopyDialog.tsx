import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { NoteNode, NoteRef } from '@/api/noteModel'
import { requestCreateNote, requestCreateNoteEdge, type NoteCreateDraft } from '@/api/noteWrites'
import { HtmlNoteEditor } from '@/components/rich-text/HtmlNoteEditor'
import { PlateEditor, type PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import type { AccountSession } from '@/features/account/accountSession'
import { expandSmartTime, localTimeText, replaceLocalDate, replaceLocalTime } from '@/utils/smartTime'
import { ensureNoteTypePaletteLoaded, getOrderedNodeTypes, normalizeNoteTypeAssignments, type NoteTypeAssignment } from '../nodeConfig'
import { NOTE_PROGRESS_HELP, parseNoteProgress } from '../noteProgress'
import { deriveLegacySemanticsFromTaxonomy, derivePrimaryCategory, isVirtualNoteCategory, NOTE_CATEGORY_DEFAULT, NOTE_CATEGORY_UNCATEGORIZED, NOTE_FORM_DEFAULT, NOTE_SCENE_DEFAULT } from '../noteSemantics'
import { getNoteTypePaletteState, subscribeNoteTypePalette } from '../noteTypePaletteState'
import { NOTE_WEIGHT_MIN, normalizeNoteWeight } from '../noteWeight'
import { NoteCategorySelector } from './NoteCategorySelector'
import { NoteDialog } from './NoteDialog'
import { NoteFormSelector } from './NoteFormSelector'
import { NoteTypeManagerDialog } from './NoteTypeManagerDialog'
import './noteCopyDialog.css'

interface Props {
  source: NoteNode
  account: AccountSession
  onClose: () => void
  onCopied: (note: NoteNode) => void
  createNote?: typeof requestCreateNote
  createEdge?: (source: NoteRef, target: NoteRef, signal: AbortSignal) => Promise<unknown>
}

function copyDraft(source: NoteNode): NoteCreateDraft {
  const noteScene = source.note_scene || source.note_kind || NOTE_SCENE_DEFAULT
  const categories = normalizeNoteTypeAssignments(source.note_categories, source.primary_category, { allowEmpty: true })
    .filter(item => !isVirtualNoteCategory(item.key))
  const taxonomy = deriveLegacySemanticsFromTaxonomy(categories, NOTE_CATEGORY_UNCATEGORIZED,
    source.note_form || NOTE_FORM_DEFAULT, noteScene)
  return {
    title: source.title, content: source.content || '', weight: normalizeNoteWeight(source.weight),
    nodeType: taxonomy.node_type, noteTypes: taxonomy.note_types,
    primaryCategory: taxonomy.primary_category, noteCategories: taxonomy.note_categories,
    noteForm: source.note_form || NOTE_FORM_DEFAULT, noteScene, noteKind: noteScene,
    completionProgressExpr: source.completion_progress_expr || null, format: source.format_type ?? 'html',
    privateLevel: source.private_level ?? 0, color: source.color ?? null, weightMode: source.weight_mode ?? null,
    customFields: [],
  }
}

function localDateText(timestamp: number) {
  const date = new Date(timestamp)
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()]
    .map(value => String(value).padStart(2, '0')).join('-')
}

function createEdgeRequest(source: NoteRef, target: NoteRef, signal: AbortSignal) {
  return requestCreateNoteEdge(source, target, { signal })
}

export function NoteCopyDialog({
  source, account, onClose, onCopied, createNote = requestCreateNote, createEdge = createEdgeRequest,
}: Props) {
  const [draft, setDraft] = useState(() => copyDraft(source))
  const content = useRef(draft.content)
  const plate = useRef<PlateEditorHandle>(null)
  const [date, setDate] = useState(() => localDateText(source.start_at))
  const [time, setTime] = useState(() => localTimeText(source.start_at))
  const [linkToNew, setLinkToNew] = useState(true)
  const [linkFromNew, setLinkFromNew] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [paletteNotice, setPaletteNotice] = useState('')
  const [managing, setManaging] = useState(false)
  const [copy, setCopy] = useState<NoteNode>()
  const request = useRef<AbortController | undefined>(undefined)
  const active = useRef(false)
  const day = replaceLocalDate(source.start_at, date)
  const expandedTime = expandSmartTime(time)
  const startAt = day === null || expandedTime === null ? null : replaceLocalTime(day, expandedTime)
  useSyncExternalStore(subscribeNoteTypePalette, getNoteTypePaletteState)
  useLayoutEffect(() => {
    active.current = true
    const generation = account.getGeneration()
    const unsubscribe = account.subscribe(() => {
      if (account.getGeneration() === generation) return
      active.current = false
      request.current?.abort()
    })
    return () => {
      active.current = false
      request.current?.abort()
      unsubscribe()
    }
  }, [account])
  useEffect(() => {
    void ensureNoteTypePaletteLoaded().catch(reason => console.warn('Failed to load note category palette', reason))
  }, [])

  function setTaxonomy(noteCategories: NoteTypeAssignment[], primaryCategory: string | null, noteForm: string | null) {
    setDraft(current => {
      const legacy = deriveLegacySemanticsFromTaxonomy(noteCategories, primaryCategory, noteForm || NOTE_FORM_DEFAULT,
        current.noteScene || NOTE_SCENE_DEFAULT)
      return {
        ...current, noteCategories: legacy.note_categories, primaryCategory: legacy.primary_category,
        noteForm: legacy.note_form, noteScene: legacy.note_scene, noteKind: legacy.note_scene,
        noteTypes: normalizeNoteTypeAssignments(legacy.note_types, legacy.node_type), nodeType: legacy.node_type,
      }
    })
  }

  function shiftDate(amount: number, year = false) {
    const current = replaceLocalDate(source.start_at, date)
    if (current === null) return
    const next = new Date(current)
    if (year) next.setFullYear(next.getFullYear() + amount)
    else next.setMonth(next.getMonth() + amount)
    setDate(localDateText(next.getTime()))
  }

  function updateBody(value: string) {
    content.current = value
    setDraft(current => ({ ...current, content: value }))
  }

  async function submit() {
    if (!active.current || request.current || copy || source.can_edit === false) return
    if (parseNoteProgress(draft.completionProgressExpr).kind === 'invalid') {
      setError('进度表达式无效，乘法请用 *，废弃标记 x 放在末尾。')
      return
    }
    if (startAt === null) {
      setError('请输入有效的起始日期和时间。')
      return
    }
    const controller = new AbortController()
    request.current = controller
    const { signal } = controller
    setError('')
    setBusy(true)
    try {
      await plate.current?.waitForImages()
      await plate.current?.flush()
      signal.throwIfAborted()
      const created = await createNote({ ...draft, startAt, content: content.current }, signal)
      signal.throwIfAborted()
      const edges: Promise<unknown>[] = []
      if (linkToNew) edges.push(createEdge(source.id, created.id, signal))
      if (linkFromNew) edges.push(createEdge(created.id, source.id, signal))
      const results = await Promise.allSettled(edges)
      signal.throwIfAborted()
      if (results.some(result => result.status === 'rejected' || result.value === null)) {
        setCopy(created)
        setError('副本已创建，部分关联未能建立。')
      } else {
        onCopied(created)
      }
    } catch (reason) {
      if (!signal.aborted) setError(errorMessage(reason))
    } finally {
      request.current = undefined
      if (!signal.aborted) setBusy(false)
    }
  }

  return <NoteDialog title="复制节点" className="note-copy-dialog" busy={busy} onClose={onClose}
    actions={<>
      <button type="button" className="note-dialog-button" disabled={busy} onClick={onClose}>{copy ? '关闭' : '取消'}</button>
      {copy
        ? <button type="button" className="note-dialog-button is-primary" onClick={() => onCopied(copy)}>打开副本</button>
        : <button type="button" className="note-dialog-button is-primary" disabled={busy} onClick={() => void submit()}>
          {busy ? '正在复制…' : '确定复制'}
        </button>}
    </>}>
    {error && <p role="alert" className="note-copy-error">{error}</p>}
    {!copy && <fieldset className="note-copy-fields" disabled={busy}>
      <label className="note-copy-field">标题
        <input value={draft.title} onChange={event => {
          const title = event.target.value
          setDraft(current => ({ ...current, title }))
        }} />
      </label>
      <div className="note-copy-row">
        <label className="note-copy-field">起始日期
          <input type="date" value={date} onChange={event => setDate(event.target.value)} />
        </label>
        <label className="note-copy-field">时间
          <input value={time} inputMode="numeric" title="支持 14、930、143015 等简写"
            onChange={event => setTime(event.target.value)}
            onBlur={() => {
              const expanded = expandSmartTime(time)
              if (expanded !== null) setTime(expanded)
            }} />
        </label>
        <div className="note-copy-row" role="group" aria-label="推移起始日期">
          <button type="button" className="note-dialog-button" onClick={() => shiftDate(1)}>+1个月</button>
          <button type="button" className="note-dialog-button" onClick={() => shiftDate(3)}>+3个月</button>
          <button type="button" className="note-dialog-button" onClick={() => shiftDate(1, true)}>+1年</button>
        </div>
      </div>
      <div className="note-copy-row" role="group" aria-label="节点属性">
        <label className="note-copy-field">权重
          <input className="note-copy-weight" type="number" min={NOTE_WEIGHT_MIN} step={1} value={draft.weight}
            onChange={event => {
              const weight = normalizeNoteWeight(event.target.valueAsNumber)
              setDraft(current => ({ ...current, weight }))
            }} />
        </label>
        <NoteCategorySelector value={draft.noteCategories} categories={getOrderedNodeTypes(startAt)} showLabel disabled={busy}
          onOpen={() => { void ensureNoteTypePaletteLoaded(true).catch(reason => setPaletteNotice(errorMessage(reason))) }}
          onChange={value => {
            const categories = normalizeNoteTypeAssignments(value, draft.primaryCategory, { allowEmpty: true })
            setTaxonomy(categories, categories.length ? derivePrimaryCategory(categories, draft.primaryCategory ?? NOTE_CATEGORY_DEFAULT) : null, draft.noteForm)
          }}
          onHelp={() => {}} onManage={() => setManaging(true)} />
        <NoteFormSelector value={draft.noteForm} showLabel disabled={busy}
          onChange={value => setTaxonomy(draft.noteCategories, draft.primaryCategory, value)} />
        <label className="note-copy-field" title={NOTE_PROGRESS_HELP}>进度
          <input className="note-copy-progress" value={draft.completionProgressExpr ?? ''}
            onChange={event => {
              const completionProgressExpr = event.target.value || null
              setDraft(current => ({ ...current, completionProgressExpr }))
            }} />
        </label>
      </div>
      {paletteNotice && <p role="status">{paletteNotice}</p>}
      <div className="note-copy-row" role="group" aria-label="关联关系">
        <label><input type="checkbox" checked={linkToNew} onChange={event => setLinkToNew(event.target.checked)} />指向新节点 (源 → 新)</label>
        <label><input type="checkbox" checked={linkFromNew} onChange={event => setLinkFromNew(event.target.checked)} />被新节点指向 (新 → 源)</label>
      </div>
      <section className="note-copy-body" aria-label="内容" inert={busy}>
        {draft.format === 'html'
          ? <HtmlNoteEditor modelValue={draft.content} onChange={updateBody} mode="simple" layout="flow" />
          : <PlateEditor ref={plate} modelValue={draft.content} onModelValueChange={updateBody} markdown={draft.format === 'markdown'} />}
      </section>
    </fieldset>}
    {managing && <NoteTypeManagerDialog onClose={() => setManaging(false)} onSaved={message => {
      setManaging(false)
      setPaletteNotice(message)
    }} />}
  </NoteDialog>
}
