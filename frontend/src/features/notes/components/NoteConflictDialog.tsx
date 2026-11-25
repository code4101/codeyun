import React from 'react'
import { platePlainText } from '@/components/rich-text/plateDocument'
import { formatNoteDateTimeDetailed } from '@/utils/dateFormat'
import type { EditableNoteFieldName, EditableNoteSnapshot } from '../noteAutoSave'
import type { NoteConflictRequest } from '../noteEditorPersistence'
import { NoteDialog } from './NoteDialog'

interface DraftDiffRow {
  label: string;
  serverText: string;
  draftText: string;
}

const normalizeDiffText = (value: unknown) => String(value ?? '').replace(/\s+/g, ' ').trim();

const htmlToDiffText = (html: unknown) => {
  const raw = String(html ?? '');
  if (!raw) return '';
  if (typeof window !== 'undefined' && typeof DOMParser !== 'undefined') {
    try {
      const doc = new DOMParser().parseFromString(raw, 'text/html');
      return normalizeDiffText(doc.body.textContent || '');
    } catch {
      // Fall back to the lightweight tag strip below.
    }
  }
  return normalizeDiffText(raw.replace(/<[^>]*>/g, ' '));
};

const truncateDiffText = (value: unknown, maxLength = 500) => {
  const text = normalizeDiffText(value);
  if (!text) return '空';
  return text.length > maxLength ? `${text.slice(0, maxLength)}...` : text;
};

const diffValueText = (snapshot: EditableNoteSnapshot, key: keyof EditableNoteSnapshot, format?: string) => {
  if (key === 'content') return format === 'plate' ? platePlainText(snapshot.content) : htmlToDiffText(snapshot.content);
  if (key === 'start_at') return formatNoteDateTimeDetailed(snapshot.start_at);
  if (key === 'note_categories') {
    return snapshot.note_categories
      .map(item => String((item as { label?: string; key?: string }).label || (item as { key?: string }).key || ''))
      .filter(Boolean)
      .join('、') || '无';
  }
  if (key === 'custom_fields') return snapshot.custom_fields.map(item => `${item[0]}=${String(item[2])}`).join('；') || '无';
  const value = snapshot[key];
  if (Array.isArray(value)) return JSON.stringify(value);
  return String(value ?? '');
};

const buildDraftDiffRows = (
  draftSnapshot: EditableNoteSnapshot,
  serverSnapshot: EditableNoteSnapshot,
  fieldNames: readonly EditableNoteFieldName[],
  format?: string
): DraftDiffRow[] => {
  const fieldLabels: Record<EditableNoteFieldName, string> = {
    title: '标题',
    content: '正文',
    weight: '权重',
    start_at: '起始时间',
    note_categories: '分类',
    primary_category: '主分类',
    note_form: '形态',
    color: '颜色',
    private_level: '私密',
    custom_fields: '自定义属性'
  };
  const fields: Array<[EditableNoteFieldName, string]> = [
    ['title', '标题'],
    ['content', '正文'],
    ['weight', '权重'],
    ['start_at', '起始时间'],
    ['note_categories', '分类'],
    ['primary_category', '主分类'],
    ['note_form', '形态'],
    ['color', '颜色'],
    ['private_level', '私密'],
    ['custom_fields', '自定义属性']
  ];

  return fields
    .filter(([key]) => fieldNames.includes(key))
    .map(([key, label]) => {
      const serverText = diffValueText(serverSnapshot, key, format);
      let draftText = diffValueText(draftSnapshot, key, format);
      if (normalizeDiffText(serverText) === normalizeDiffText(draftText)) {
        draftText = `${draftText || '空'}（底层${fieldLabels[key]}结构不同）`;
      }
      return { label, serverText, draftText };
    })
    .filter((item): item is DraftDiffRow => Boolean(item));
};
export function NoteConflictDialog({ request, format, resolve }: {
  request: NoteConflictRequest; format?: string; resolve: (keep: boolean) => void
}) {
  const { kind, draft, server, fields } = request
  const rows = buildDraftDiffRows(draft.snapshot, server, fields, format)
  return <NoteDialog title={kind === 'save' ? '合并同时发生的编辑' : '合并未保存的编辑'} className="draft-restore-dialog"
    actions={<>
      <button type="button" className="note-dialog-button" onClick={() => resolve(false)}>使用服务器版本</button>
      <button type="button" className="note-dialog-button is-primary" onClick={() => resolve(true)}>
        {kind === 'save' ? '保留我的编辑' : '保留本地编辑'}
      </button>
    </>}>
    <p className="draft-restore-summary">
      检测到 {formatNoteDateTimeDetailed(draft.updatedAt)} 的未保存编辑，服务器也修改了相同字段。
    </p>
    <div className="draft-diff-panel" tabIndex={0} aria-label="服务器版本与本地草稿的差异">
      {rows.length ? <>
        <div className="draft-diff-head"><span>字段</span><span>服务器版本</span><span>本地草稿</span></div>
        {rows.slice(0, 6).map(row => <div className="draft-diff-row" key={row.label}>
          <span className="draft-diff-label">{row.label}</span>
          <span className="draft-diff-value" title={normalizeDiffText(row.serverText)}>{truncateDiffText(row.serverText)}</span>
          <span className="draft-diff-value is-draft" title={normalizeDiffText(row.draftText)}>{truncateDiffText(row.draftText)}</span>
        </div>)}
        {rows.length > 6 && <div className="draft-diff-more">还有 {rows.length - 6} 项差异</div>}
      </> : <div className="draft-diff-empty">没有检测到可展示的字段差异</div>}
    </div>
  </NoteDialog>
}

