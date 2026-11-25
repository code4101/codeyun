import React, { useEffect, useRef, useState } from 'react'
import { fetchPdfAccess, updatePdfAccess, type PdfAccessGrantUpdate, type PdfAccessResponse } from '@/api/pdfDocuments'
import { BookshelfDialog } from '../library/BookshelfDialog'
import './pdfReaderControls.css'

export function PdfShareDialog({ documentId, onClose }: { documentId: number; onClose: () => void }) {
  const [access, setAccess] = useState<PdfAccessResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const pending = useRef(false)
  const isPublic = Boolean(access?.grants.some(grant => grant.subject_type === 'anonymous' && grant.role === 'viewer'))
  const publicUrl = `${window.location.origin}/reader?id=${documentId}`

  useEffect(() => {
    const request = new AbortController()
    setLoading(true)
    setError('')
    void fetchPdfAccess(documentId, request.signal).then(result => {
      if (!request.signal.aborted) setAccess(result)
    }).catch(() => {
      if (!request.signal.aborted) setError('读取分享设置失败')
    }).finally(() => {
      if (!request.signal.aborted) setLoading(false)
    })
    return () => request.abort()
  }, [documentId, attempt])

  async function changePublic(enabled: boolean) {
    if (!access || loading || pending.current) return
    pending.current = true
    setSaving(true)
    setError('')
    setStatus('')
    try {
      const grants: PdfAccessGrantUpdate[] = access.grants.filter(grant => grant.subject_type !== 'anonymous').map(grant => ({
        subject_type: grant.subject_type, subject_user_id: grant.subject_user_id ?? null,
        username: grant.username || undefined, role: grant.role,
      }))
      if (enabled) grants.push({ subject_type: 'anonymous', subject_user_id: null, role: 'viewer' })
      setAccess(await updatePdfAccess(documentId, grants))
    } catch {
      setError('更新分享设置失败')
    } finally {
      pending.current = false
      setSaving(false)
    }
  }

  async function copyLink() {
    setStatus('')
    try {
      await navigator.clipboard.writeText(publicUrl)
      setStatus('链接已复制')
    } catch {
      setStatus('当前浏览器不允许自动复制')
    }
  }

  return <BookshelfDialog title="分享 PDF" width={420} busy={saving} error={error} onClose={onClose}
    actions={<button type="button" disabled={saving} onClick={onClose}>关闭</button>}>
    <div className="bookshelf-dialog-form" aria-busy={loading || saving}>
      <label className="pdf-share-toggle">
        公开查看<input type="checkbox" role="switch" checked={isPublic} disabled={!access || loading || saving}
          onChange={event => { void changePublic(event.currentTarget.checked) }} />
      </label>
      {loading && <p role="status">正在读取分享设置…</p>}
      {!loading && !access && <button type="button" onClick={() => setAttempt(value => value + 1)}>重新加载</button>}
      {isPublic && <div className="pdf-share-link">
        <input aria-label="公开链接" readOnly value={publicUrl} onFocus={event => event.currentTarget.select()} />
        <button type="button" disabled={saving} onClick={() => { void copyLink() }}>复制</button>
      </div>}
      {status && <p role="status">{status}</p>}
    </div>
  </BookshelfDialog>
}
