import React, { useEffect, useRef, useState } from 'react'
import { fetchPdfBookshelfAccess, updatePdfBookshelfAccess, type PdfAccessGrantItem } from '@/api/pdfDocuments'
import { PermissionPanelView } from '@/features/access/components/PermissionPanelView'
import { BookshelfDialog } from './BookshelfDialog'

export interface ShareDialogModel {
  kind: 'shelf-share'
  shelf: { id: string; name: string }
  onClose: () => void
  onSaved: () => void
}
const keyOf = (member: PdfAccessGrantItem) => member.subject_user_id == null
  ? member.subject_key : `user:${member.subject_user_id}`

export function BookshelfShareDialog({ shelf, onClose, onSaved }: ShareDialogModel) {
  const [grants, setGrants] = useState<PdfAccessGrantItem[]>()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const live = useRef(true)
  const pending = useRef(false)

  useEffect(() => {
    let active = true
    live.current = true
    setLoading(true)
    setError('')
    void fetchPdfBookshelfAccess(shelf.id).then(access => {
      if (active) setGrants(access.grants.filter(grant => grant.subject_type === 'user'))
    }).catch(() => {
      if (active) setError('读取书柜分享设置失败')
    }).finally(() => {
      if (active) setLoading(false)
    })
    return () => { active = false; live.current = false }
  }, [shelf.id, attempt])

  async function save() {
    if (!grants || pending.current) return
    pending.current = true
    setSaving(true)
    setError('')
    try {
      await updatePdfBookshelfAccess(shelf.id, grants.map(member => ({
        subject_type: 'user', subject_user_id: member.subject_user_id ?? null, username: member.username, role: 'viewer',
      })))
      if (live.current) onSaved()
    } catch {
      if (live.current) setError('更新分享失败，请确认账号名称')
    } finally {
      pending.current = false
      if (live.current) setSaving(false)
    }
  }
  return <BookshelfDialog title={`分享书柜“${shelf.name}”`} width={470} busy={saving} error={error} onClose={onClose} actions={<>
    <button type="button" disabled={saving} onClick={onClose}>取消</button>
    {!loading && !grants && <button type="button" onClick={() => retry(value => value + 1)}>重试</button>}
    <button type="button" className="primary" disabled={!grants || saving} onClick={() => void save()}>
      {saving ? '保存中…' : '保存'}
    </button>
  </>}>
    {loading && <p role="status">正在读取分享设置…</p>}
    {grants && <PermissionPanelView rows={[{
      id: 'shelf-viewers', label: '只读', description: '可打开书柜内的藏书', placeholder: '搜索账号或昵称', shared: [],
      members: grants.map(member => ({ key: keyOf(member), label: member.nickname || member.username,
        hint: member.nickname ? member.username : undefined })),
    }]} disabled={saving} onAdd={(_, candidate) => {
      const username = candidate.username
      if (!username || candidate.userId === undefined) return
      setGrants(old => old?.some(member => keyOf(member) === candidate.key
          || member.username.toLowerCase() === username.toLowerCase()) ? old : old?.concat({
        subject_type: 'user', subject_key: candidate.key, subject_user_id: candidate.userId,
        username, nickname: candidate.label === username ? '' : candidate.label.replace(`（${username}）`, ''), role: 'viewer',
      }))
    }} onRemove={(_, key) => setGrants(old => old?.filter(member => keyOf(member) !== key))} />}
  </BookshelfDialog>
}
