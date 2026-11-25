import React, { useLayoutEffect, useRef, useState, type Ref } from 'react'
import axios from 'axios'
import type { NoteNode } from '@/api/noteModel'
import { noteKey } from '@/api/noteModel'
import type { NoteRepository } from '@/api/noteRepository'
import { errorMessage } from '@/api/httpErrors'
import { submitConversationDraft } from '@/api/agentTasks'
import { applyNoteClassification, requestNoteClassification } from '@/api/noteClassification'
import type { AccountSession } from '@/features/account/accountSession'
import { useDocumentAgentTasks } from '@/features/agent-tasks/documentAgentTasks'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import { putJsonKeepalive } from '@/utils/keepaliveRequest'
import { createSaveMutationId, getSaveClientInstanceId } from '@/utils/saveMutationIdentity'
import type { EditableNoteExpectedFields, EditableNoteFieldName, EditableNotePatch } from '../noteAutoSave'
import type { NoteEditorHeaderTargets, NoteEditorToolTargets } from '../noteEditorHeader'
import { postNoteSyncMessage } from '../noteSync'
import { NoteCopyDialog } from './NoteCopyDialog'
import { NoteDialog } from './NoteDialog'
import { NoteDocAccessDialog } from './NoteDocAccessDialog'
import { NoteTitleActions } from './NoteTitleActions'
import { SharedNoteEditor, type EditorScope, type SharedNoteEditorHandle } from './SharedNoteEditor'
import type { EditorSlot } from './SharedNoteEditorView'
import './noteDetailPanel.css'

export interface NoteDetailPanelProps {
  noteId: string
  account: AccountSession
  headerTargets?: NoteEditorHeaderTargets
  toolTargets?: NoteEditorToolTargets
  editorRef?: Ref<SharedNoteEditorHandle>
  cachedNote?: NoteNode
  store: Pick<NoteRepository,
    'fetchNoteDetail' | 'updateNote' | 'getNoteById' | 'applyLocalNoteDraft'
    | 'deleteNote' | 'createNoteDraft' | 'createEdge' | 'addTab'>
  documentHref: (noteRef: string) => string
  onUpdate: (note: NoteNode) => void
  onCreate: (note: NoteNode) => void
  onDelete: (id: string) => void
  notice: (notice: HtmlEditorNotice) => void
}

const docRef = (note: NoteNode) => noteKey(note.numeric_id || note.id)
const editable = (note: NoteNode) => note.can_edit !== false && note.access?.capabilities.can_edit_content !== false
const canShare = (note: NoteNode) => note.access?.capabilities.can_manage_access ?? editable(note)
const agent = { connect: useDocumentAgentTasks, submit: submitConversationDraft }

function ownNote(note: NoteNode): NoteNode {
  return JSON.parse(JSON.stringify({ ...note, content: note.content || '', private_level: note.private_level ?? 0 }))
}

function savePayload(note: NoteNode, patch: EditableNotePatch, expected: EditableNoteExpectedFields) {
  return {
    ...(Object.keys(patch).length ? patch : note),
    base_version: note.version || 1,
    expected_fields: expected,
    mutation_id: createSaveMutationId(),
    client_instance_id: getSaveClientInstanceId(),
  }
}

export function NoteDetailPanel(props: NoteDetailPanelProps) {
  const { noteId, account, store, cachedNote, onUpdate, onCreate, onDelete, notice } = props
  const [note, setNote] = useState<NoteNode>()
  const [attempt, retry] = useState(0)
  const [failed, setFailed] = useState(false)
  const [reading, setReading] = useState(false)
  const [dialog, setDialog] = useState<'copy' | 'share' | 'delete' | 'markdown'>()
  const [classifying, setClassifying] = useState(false)
  const [busy, setBusy] = useState(false)
  const current = useRef<NoteNode | undefined>(undefined)
  const classification = useRef<AbortController | null>(null)
  const lifetime = useRef<AbortController | null>(null)
  const generation = useRef(account.getGeneration())
  const authenticated = Boolean(account.getSnapshot().token)
  const accountCurrent = () => account.getGeneration() === generation.current
  const close = () => setDialog(undefined)

  function show(next: NoteNode | undefined) {
    const value = next && ownNote(next)
    current.current = value
    setNote(value)
  }

  useLayoutEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    let request = 0
    const alive = () => !controller.signal.aborted && accountCurrent()
    const refresh = async (force = false) => {
      if (!alive() || (force && !current.current)) return
      const run = ++request
      const loaded = await store.fetchNoteDetail(noteId, { force, silent: true })
      if (!alive() || request !== run) return
      if (!loaded) { if (!force) setFailed(true); return }
      const cached = store.getNoteById(noteId) || loaded
      show({ ...current.current, ...cached, content: loaded.content, private_level: loaded.private_level ?? cached.private_level })
    }
    const focus = () => { void refresh(true) }
    const visibility = () => { if (document.visibilityState === 'visible') focus() }
    const unsubscribe = account.subscribe(() => {
      if (!accountCurrent()) { controller.abort(); classification.current?.abort() }
    })
    setFailed(false)
    show(undefined)
    void refresh()
    window.addEventListener('focus', focus)
    document.addEventListener('visibilitychange', visibility)
    return () => {
      controller.abort()
      classification.current?.abort()
      unsubscribe()
      window.removeEventListener('focus', focus)
      document.removeEventListener('visibilitychange', visibility)
    }
  }, [account, noteId, store, attempt])

  useLayoutEffect(() => {
    const selected = current.current
    if (!selected || !cachedNote || cachedNote.content === undefined || noteKey(cachedNote.id) !== noteKey(selected.id) || !accountCurrent()) return
    show({ ...selected, ...cachedNote })
  }, [cachedNote])

  function canWrite(target: NoteNode) {
    const selected = current.current
    return Boolean(selected && accountCurrent() && noteKey(selected.id) === noteKey(target.id) && editable(selected))
  }

  async function save(target: NoteNode, patch: EditableNotePatch = {}, expected: EditableNoteExpectedFields = {}) {
    if (!canWrite(target)) throw new Error('没有节点编辑权限')
    try {
      const updated = await store.updateNote(target.id, savePayload(target, patch, expected), { silent: true, throwOnError: true })
      if (!updated) throw new Error('保存失败')
      if (accountCurrent()) onUpdate(store.getNoteById(target.id) || updated)
      return updated
    } catch (reason) {
      if (axios.isAxiosError(reason) && reason.response?.status === 409 && accountCurrent()) {
        const latestNote = await store.fetchNoteDetail(target.id, { force: true, silent: true })
        if (latestNote) return {
          kind: 'conflict' as const, latestNote,
          conflictingFields: (reason.response.data?.detail?.conflicting_fields || []) as EditableNoteFieldName[],
        }
      }
      throw reason
    }
  }

  function saveKeepalive(target: NoteNode, patch: EditableNotePatch = {}, expected: EditableNoteExpectedFields = {}) {
    if (!canWrite(target)) return
    const outgoing = savePayload(target, patch, expected)
    if ('start_at' in outgoing && typeof outgoing.start_at === 'number') outgoing.start_at /= 1000
    if (typeof expected.start_at === 'number' && expected.start_at > 10_000_000_000) {
      outgoing.expected_fields = { ...expected, start_at: expected.start_at / 1000 }
    }
    putJsonKeepalive(`/api/notes/${encodeURIComponent(noteKey(target.id))}`, outgoing)
  }

  function active(target: NoteNode) {
    return !lifetime.current?.signal.aborted && canWrite(target)
  }

  async function categorize(target: NoteNode) {
    if (!active(target) || !authenticated || classification.current) return
    const controller = new AbortController()
    classification.current = controller
    setClassifying(true)
    try {
      const result = await requestNoteClassification(docRef(target), controller.signal)
      if (controller.signal.aborted || !active(target) || !current.current) return
      const next = noteKey(result.note.id) === noteKey(target.id) ? applyNoteClassification(current.current, result.note) : result.note
      show(next)
      store.applyLocalNoteDraft(next)
      postNoteSyncMessage(result.note)
      onUpdate(next)
      notice({ kind: 'success', message: result.summary || '已完成 AI 分类' })
    } catch (reason) {
      if (!controller.signal.aborted && active(target)) notice({ kind: 'error', message: errorMessage(reason) })
    } finally {
      classification.current = null
      if (!controller.signal.aborted) setClassifying(false)
    }
  }

  async function confirm(target: NoteNode, command: 'delete' | 'markdown') {
    if (!active(target) || busy) return
    setBusy(true)
    try {
      if (command === 'delete') {
        if (await store.deleteNote(target.id) && active(target)) {
          show(undefined)
          close()
          onDelete(noteKey(target.id))
        }
      } else {
        const { default: TurndownService } = await import('turndown')
        if (!active(target) || !current.current) return
        const converter = new TurndownService({ headingStyle: 'atx', codeBlockStyle: 'fenced', br: '<br>' })
        converter.addRule('emptyParagraphs', {
          filter: node => node.nodeName === 'P' && ['', '<br>'].includes(node.innerHTML.trim()),
          replacement: () => '\n\n<br>\n\n',
        })
        converter.addRule('preserveBr', { filter: ['br'], replacement: () => '<br>\n' })
        const next: NoteNode = { ...current.current, content: converter.turndown(current.current.content || ''), format_type: 'markdown' }
        show(next)
        onUpdate(next)
        close()
        notice({ kind: 'success', message: '转换成功，请检查内容。如无误可等待自动保存或手动保存' })
      }
    } catch (reason) {
      if (active(target)) notice({ kind: 'error', message: errorMessage(reason) })
    } finally {
      if (!lifetime.current?.signal.aborted) setBusy(false)
    }
  }

  function openGraph(target: NoteNode, mode: 'planetary' | 'satellite') {
    const suffix = mode === 'planetary' ? '行星图' : '卫星图'
    const id = noteKey(target.id)
    store.addTab({
      id: `planet-${id}-${mode}`, label: `${target.title.slice(0, 8) || 'Untitled'} - ${suffix}`,
      type: 'planet', data: { noteId: id, mode }, closable: true,
    })
  }

  function outlet(slot: EditorSlot, { note: target, readonly }: EditorScope) {
    if (slot === 'actions') return <>
      {!readonly && <button type="button" className="note-detail-action body-mode-switch"
        title={reading ? '切换到编辑模式' : '切换到只读模式'} onClick={() => setReading(!reading)}>
        {reading ? '编辑' : '只读'}
      </button>}
      <NoteTitleActions compact readonly={readonly} docHref={props.documentHref(docRef(target))}
        showDocLink={authenticated} showShare={authenticated} canShare={authenticated && canShare(target)}
        canCopy={!readonly} canDelete={!readonly} onShare={() => setDialog('share')}
        onCopy={() => setDialog('copy')} onDelete={() => setDialog('delete')} />
    </>
    return <div className="note-detail-tools">
      {(target.format_type ?? 'html') === 'html' && <button type="button" className="note-detail-action"
        disabled={readonly} title="将 HTML 正文转为 Markdown" onClick={() => setDialog('markdown')}>转为 MD</button>}
      <button type="button" className="note-detail-action" disabled={readonly || classifying || !authenticated}
        title="根据当前标题和已标注条目识别分类、形态" onClick={() => void categorize(target)}>
        {classifying ? '分类中…' : 'AI分类'}
      </button>
      <button type="button" className="note-detail-action" disabled={readonly || !target.edge_count}
        title="展示该节点所在的完整关联网络" onClick={() => openGraph(target, 'planetary')}>行星图</button>
      <button type="button" className="note-detail-action" disabled={readonly || !target.out_degree}
        title="展示该节点向下延伸的关联网络" onClick={() => openGraph(target, 'satellite')}>卫星图</button>
    </div>
  }

  return <div className="note-detail-panel">
    {failed ? <div className="detail-load-error" role="alert">
      <span>正文加载失败</span><button type="button" className="note-dialog-button" onClick={() => retry(attempt + 1)}>重试</button>
    </div> : <SharedNoteEditor ref={props.editorRef} modelValue={note} headerTargets={props.headerTargets} toolTargets={props.toolTargets}
      loading={Boolean(noteId && !note)} emptyText={noteId ? '节点未就绪' : '未选择节点'}
      readonly={note ? !editable(note) : false} showPrivateToggle editorLayout="fill"
      bodyReading={reading || Boolean(note && !editable(note))} agent={agent} notice={notice} outlet={outlet}
      onSave={save} onSaveKeepalive={saveKeepalive} onEditBody={() => setReading(false)}
      onUpdate={value => {
        const selected = current.current
        if (selected && accountCurrent() && noteKey(selected.id) === noteKey(value.id)) {
          current.current = { ...value, access: selected.access, can_edit: selected.can_edit }
        }
      }}
      onSaved={value => { if (accountCurrent()) show(value) }} onDraft={value => {
        if (!accountCurrent()) return
        show(value)
        store.applyLocalNoteDraft(value)
      }} />}
    {note && editable(note) && dialog === 'copy' && <NoteCopyDialog source={current.current ?? note} account={account}
      createNote={store.createNoteDraft}
      createEdge={(source, target, signal) => store.createEdge(source, target, undefined, undefined, signal)}
      onClose={close} onCopied={value => {
        onCreate(value)
        close()
        notice({ kind: 'success', message: '复制成功' })
      }} />}
    {note && authenticated && canShare(note) && dialog === 'share' &&
      <NoteDocAccessDialog account={account} noteRef={docRef(note)} title={note.title} onClose={close} onSaved={access => {
        if (!current.current) return
        const value = { ...current.current, access, can_edit: access.capabilities.can_edit_content }
        show(value)
        onUpdate(value)
        notice({ kind: 'success', message: '权限设置已保存' })
      }} />}
    {note && editable(note) && (dialog === 'delete' || dialog === 'markdown') && <NoteDialog
      title={dialog === 'delete' ? '删除节点' : '尝试转为 Markdown (Beta)'} busy={busy} onClose={close}
      actions={<>
        <button type="button" className="note-dialog-button" disabled={busy} onClick={close}>取消</button>
        <button type="button" className="note-dialog-button is-primary" disabled={busy} onClick={() => void confirm(note, dialog)}>
          {dialog === 'delete' ? '移入回收站' : '尝试转换'}
        </button>
      </>}>
      <p>{dialog === 'delete' ? '确定要将这个节点移入回收站吗？' : '转换可能丢失复杂排版和业务标记。请在保存前检查内容。'}</p>
    </NoteDialog>}
  </div>
}
