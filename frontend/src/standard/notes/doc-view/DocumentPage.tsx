import React, { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { applyNoteClassification, requestNoteClassification } from '@/api/noteClassification'
import { noteKey, type NoteNode } from '@/api/noteModel'
import { deleteNoteResource } from '@/api/noteTrash'
import { NoteDocumentEditor, type NoteDocumentEditorHandle } from '@/features/notes/components/NoteDocumentEditor'
import { NoteDocAccessDialog } from '@/features/notes/components/NoteDocAccessDialog'
import { NoteDialog } from '@/features/notes/components/NoteDialog'
import { NoteTitleActions } from '@/features/notes/components/NoteTitleActions'
import type { EditorScope } from '@/features/notes/components/SharedNoteEditor'
import type { EditorSlot } from '@/features/notes/components/SharedNoteEditorView'
import { postNoteSyncMessage } from '@/features/notes/noteSync'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DocOutline, useDocumentOutline } from './DocOutline'
import { DocumentExtras } from './DocumentExtras'
import './documentPage.css'

const documentRef = (note: NoteNode) => noteKey(note.numeric_id || note.id)
type Dialog = 'share' | 'copy' | 'queue' | 'delete' | 'markdown'

export function DocumentPage({ route, navigation, account }: ReactRouteServices) {
  const id = String([route.params.noteId].flat()[0] || '').trim()
  const [note, setNote] = useState<NoteNode | null>(null)
  const [dialog, setDialog] = useState<Dialog>()
  const [message, setMessage] = useState<{ text: string; error?: boolean }>()
  const [busy, setBusy] = useState(false)
  const [categorizing, setCategorizing] = useState(false)
  const editor = useRef<NoteDocumentEditorHandle>(null)
  const shell = useRef<HTMLDivElement>(null)
  const current = useRef<{ id: string; note: NoteNode | null }>({ id, note })
  const writing = useRef(false)
  const classification = useRef<AbortController | null>(null)
  const lifetime = useRef(false)
  const outline = useDocumentOutline(shell, note)
  const close = useCallback(() => setDialog(undefined), [])

  useLayoutEffect(() => {
    lifetime.current = true
    return () => { lifetime.current = false }
  }, [])
  useLayoutEffect(() => { current.current = { id, note } }, [id, note])
  useLayoutEffect(() => {
    const generation = account.getGeneration()
    const unsubscribe = account.subscribe(() => {
      if (account.getGeneration() !== generation) classification.current?.abort()
    })
    return () => {
      classification.current?.abort()
      unsubscribe()
    }
  }, [account, id])
  useLayoutEffect(() => {
    setDialog(undefined)
    setMessage(undefined)
  }, [id])
  useLayoutEffect(() => {
    document.title = `${note?.title?.trim() || '文档'} - CodeYun`
  }, [note?.title])
  useLayoutEffect(() => {
    if (!message || message.error) return
    const timer = window.setTimeout(() => setMessage(undefined), 3500)
    return () => window.clearTimeout(timer)
  }, [message])

  function onLoaded(value: NoteNode | null, loadedRef: string | null) {
    if (!value || loadedRef !== id) return
    const canonical = documentRef(value)
    if (!canonical || canonical === id) return
    const url = new URL(route.fullPath, window.location.origin)
    const target = `/doc/${encodeURIComponent(canonical)}${url.search}${url.hash}`
    if (navigation.replaceCurrent) navigation.replaceCurrent(route.fullPath, target)
    else navigation.replace(target)
  }

  const manageAccess = (value: NoteNode) => value.access?.capabilities.can_manage_access ?? value.can_edit === true
  const canEdit = (value: NoteNode) => value.can_edit === true && value.access?.capabilities.can_edit_content !== false
  function guard(target: NoteNode) {
    const generation = account.getGeneration()
    const selected = current.current.id
    return () => lifetime.current && generation === account.getGeneration() && current.current.id === selected
      && noteKey(current.current.note?.id) === noteKey(target.id) && Boolean(current.current.note && canEdit(current.current.note))
  }

  async function categorize(target: NoteNode) {
    if (writing.current || !canEdit(target)) return
    const active = guard(target)
    const controller = new AbortController()
    classification.current = controller
    writing.current = true
    setCategorizing(true)
    setMessage(undefined)
    try {
      const updated = await requestNoteClassification(documentRef(target), controller.signal)
      if (controller.signal.aborted || !active()) return
      postNoteSyncMessage(updated.note)
      if (documentRef(updated.note) !== documentRef(target)) onLoaded(updated.note, id)
      else editor.current?.updateNote(target.id, value => applyNoteClassification(value, updated.note))
      setMessage({ text: updated.summary || '已完成 AI 分类' })
    } catch (reason) {
      if (!controller.signal.aborted && active()) setMessage({ text: errorMessage(reason), error: true })
    } finally {
      classification.current = null
      writing.current = false
      if (lifetime.current) setCategorizing(false)
    }
  }

  async function remove(target: NoteNode) {
    if (writing.current || !canEdit(target)) return
    const active = guard(target)
    writing.current = true
    setBusy(true)
    try {
      await deleteNoteResource(target.id)
      if (!active()) return
      close()
      navigation.push('/notes/center')
    } catch (reason) {
      if (active()) {
        close()
        setMessage({ text: errorMessage(reason), error: true })
      }
    } finally {
      writing.current = false
      if (lifetime.current) setBusy(false)
    }
  }

  function openGraph(target: NoteNode, mode: 'planetary' | 'satellite') {
    if (!canEdit(target) || (mode === 'satellite' ? target.out_degree ?? 0 : target.edge_count ?? 0) <= 0) return
    navigation.push(`/notes/center?${new URLSearchParams({ graphNote: noteKey(target.id), graphMode: mode })}`)
  }

  function outlet(slot: EditorSlot, { note: target, readonly }: EditorScope) {
    if (slot === 'actions') return <NoteTitleActions readonly={readonly} showDocLink={false}
      showShare={!readonly && manageAccess(target)} showCopy={!readonly} showDelete={!readonly}
      onShare={() => setDialog('share')} onCopy={() => setDialog('copy')} onDelete={() => setDialog('delete')} />
    return <>
      {(!target.format_type || target.format_type === 'html') && <button type="button" className="note-dialog-button"
        disabled={readonly} title="预览 Markdown 转换结果" onClick={() => setDialog('markdown')}>转为 MD</button>}
      <button type="button" className="note-dialog-button" disabled={readonly || categorizing}
        title="根据当前标题及已有元数据识别分类、形态、阶段" onClick={() => void categorize(target)}>
        {categorizing ? '分类中…' : 'AI分类'}
      </button>
      <button type="button" className="note-dialog-button" onClick={() => setDialog('queue')}>任务队列</button>
      <button type="button" className="note-dialog-button" disabled={readonly || !(target.edge_count ?? 0)}
        title="展示该节点所在的完整关联网络" onClick={() => openGraph(target, 'planetary')}>行星图</button>
      <button type="button" className="note-dialog-button" disabled={readonly || !(target.out_degree ?? 0)}
        title="展示该节点向下延伸的发展网络" onClick={() => openGraph(target, 'satellite')}>卫星图</button>
    </>
  }

  return <div className="doc-resource-page">
    <main className={`doc-main${outline.items.length ? ' has-outline' : ''}`}>
      <section ref={shell} className="doc-editor-shell">
        <div className="doc-editor-frame">
          {!id ? <p role="status" className="doc-empty">文档地址无效</p>
            : <NoteDocumentEditor ref={editor} documentRef={id} showPrivateToggle
              unavailableText="文档不存在或不可访问" outlet={outlet}
              onState={setNote} onLoaded={onLoaded} notice={({ kind, message }) => setMessage({ text: message, error: kind === 'error' })} />}
        </div>
      </section>
      {outline.items.length > 0 && <DocOutline {...outline} />}
    </main>
    {message && <div className={`shared-note-notice${message.error ? ' is-error' : ''}`} role={message.error ? 'alert' : 'status'}>
      {message.text}
      {message.error && <button type="button" aria-label="关闭错误提示" className="note-dialog-close" onClick={() => setMessage(undefined)}>×</button>}
    </div>}
    {note && dialog === 'share' && canEdit(note) && manageAccess(note) && <NoteDocAccessDialog account={account}
      noteRef={documentRef(note)} title={note.title} onClose={close} onSaved={access => {
        editor.current?.updateNote(note.id, value => ({ ...value, access, can_edit: access.capabilities.can_edit_content }))
      }} />}
    {note && dialog === 'delete' && canEdit(note) && <NoteDialog title="删除文档" onClose={close} busy={busy}
      actions={<>
        <button type="button" className="note-dialog-button" onClick={close} disabled={busy}>取消</button>
        <button type="button" className="note-dialog-button is-primary" disabled={busy} onClick={() => void remove(note)}>移入回收站</button>
      </>}>
      <p>确定要将这个文档移入回收站吗？</p>
    </NoteDialog>}
    {note && canEdit(note) && (dialog === 'copy' || dialog === 'queue' || dialog === 'markdown') &&
      <DocumentExtras key={`${id}:${dialog}`} kind={dialog} account={account} note={note} noteRef={documentRef(note)}
        onClose={close} onCopied={copied => {
          close()
          navigation.push(`/doc/${encodeURIComponent(documentRef(copied))}`)
        }} />}
  </div>
}
