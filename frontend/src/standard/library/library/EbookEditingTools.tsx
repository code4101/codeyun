import React from 'react'
import type { EbookSourceSyncReport } from '@/api/linuxDoBooks'
import { BookshelfDialog } from './BookshelfDialog'
import './ebookEditingTools.css'

export function EbookEditingToolbar({ saving, onCancel, onSave }: {
  saving: boolean
  onCancel: () => void
  onSave: () => void
}) {
  return <header className="ebook-editing-toolbar" aria-busy={saving || undefined}>
    <button type="button" disabled={saving} onClick={onCancel}>取消</button>
    <button type="button" className="primary" disabled={saving} onClick={onSave}>{saving ? '保存中…' : '完成'}</button>
  </header>
}

export function EbookSourceEditor({ value, filename, onChange }: {
  value: string
  filename: string
  onChange: (value: string) => void
}) {
  return <textarea value={value} onChange={event => onChange(event.currentTarget.value)} className="ebook-source-editor"
    aria-label={`编辑 ${filename} 正文`} spellCheck={false} />
}

export function EbookSyncDialog({ preview, busy, error, onConfirm, onClose }: {
  preview: EbookSourceSyncReport
  busy: boolean
  error: string
  onConfirm: () => void
  onClose: () => void
}) {
  const conflicts = preview.conflicts.length
  const failures = Object.keys(preview.errors).length
  return <BookshelfDialog title="同步原站" width={480} busy={busy} error={error} onClose={onClose} actions={<>
    <button type="button" disabled={busy} onClick={onClose}>取消</button>
    <button type="button" className="primary" disabled={busy} onClick={onConfirm}>
      {busy ? '同步中…' : preview.updated.length || preview.added.length ? '同步可更新章节' : '保存同步基线'}
    </button>
  </>}>
    <p>检查 {preview.checked} 个原站章节，可更新 {preview.updated.length} 章、新增 {preview.added.length} 章。</p>
    {conflicts > 0 && <p>{conflicts} 章有冲突，将保留旧内容。</p>}
    {failures > 0 && <p>{failures} 页读取失败，将保留旧内容。</p>}
    <p>笔记、高亮和原有章节编号保留。</p>
  </BookshelfDialog>
}
