import React, { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { fetchNoteDocAccess, updateNoteDocAccess, type NoteDocResourceAccess } from '@/api/noteDocAccess'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import { PermissionPanelView } from '@/features/access/components/PermissionPanelView'
import type { AccountSession } from '@/features/account/accountSession'
import { accessRows, accessSubjects, accessUpdates, addAccessMember, removeAccessMember, type AccessSubjectDraft } from './noteDocAccessDraft'

interface NoteDocAccessDialogProps {
  noteRef: string
  title: string
  onClose: () => void
  onSaved?: (access: NoteDocResourceAccess) => void
  account?: Pick<AccountSession, 'getGeneration' | 'subscribe'> | null
  children?: ReactNode
}

export function NoteDocAccessDialog({ noteRef, title, onClose, onSaved, account, children }: NoteDocAccessDialogProps) {
  const [subjects, setSubjects] = useState<AccessSubjectDraft[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const mounted = useRef(false)
  const accountGeneration = useRef(account?.getGeneration())
  const current = () => mounted.current && accountGeneration.current === account?.getGeneration()

  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const stop = account?.subscribe(() => {
      if (accountGeneration.current !== account.getGeneration()) {
        controller.abort()
        onClose()
      }
    })
    void fetchNoteDocAccess(noteRef, controller.signal).then(detail => {
      if (controller.signal.aborted || !current()) return
      if (!detail.access.capabilities.can_manage_access) throw new Error('没有管理权限')
      setSubjects(accessSubjects(detail))
    }).catch(reason => {
      if (!controller.signal.aborted && current()) setError(`读取设置权限失败：${errorMessage(reason)}`)
    }).finally(() => {
      if (!controller.signal.aborted && current()) setLoading(false)
    })
    return () => { stop?.(); controller.abort() }
  }, [noteRef, account, onClose])

  async function save() {
    if (!subjects || pending.current || !current()) return
    pending.current = true
    setSaving(true)
    setError('')
    try {
      const detail = await updateNoteDocAccess(noteRef, accessUpdates(subjects))
      if (!current()) return
      onSaved?.(detail.access)
      onClose()
    } catch (reason) {
      if (current()) setError(`保存权限设置失败：${errorMessage(reason)}`)
    } finally {
      pending.current = false
      if (current()) setSaving(false)
    }
  }

  return <AccessDialog title={`设置权限：${title}`} onClose={onClose} saving={saving} actions={<>
    <button type="button" autoFocus disabled={saving} onClick={onClose}>取消</button>
    <button type="button" className="access-dialog-primary" disabled={loading || saving || !subjects}
      onClick={() => void save()}>{saving ? '保存中…' : '保存'}</button>
  </>}>
    {loading && <p role="status">正在读取权限…</p>}
    {subjects && <PermissionPanelView rows={accessRows(subjects)} disabled={saving}
      onAdd={(row, candidate) => setSubjects(previous => previous && addAccessMember(previous, row, candidate))}
      onRemove={(row, key) => setSubjects(previous => previous && removeAccessMember(previous, row, key))} />}
    {subjects?.some(item => item.inherited && item.own === null) && <p className="access-dialog-note access-dialog-note-after">
      虚线成员继承自引用本文档的图，在这里去掉只影响本文档。
    </p>}
    {subjects && children}
    {error && <p role="alert" className="access-dialog-error">{error}</p>}
  </AccessDialog>
}
