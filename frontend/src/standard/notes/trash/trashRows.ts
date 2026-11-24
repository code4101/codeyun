import { fetchDeletedNotes } from '@/api/noteTrash'
import { fetchNoteSheetTrash, type NoteSheetTrashResponse } from '@/api/noteSheets'

type TrashKind = 'note' | 'workbook' | 'sheet'
export const trashLabels: Record<TrashKind, string> = { note: '文档', workbook: '工作簿', sheet: '工作表' }

export interface TrashRow {
  key: string
  kind: TrashKind
  id: number
  title: string
  deletedAt: number | null
  context: string
}

const emptySheetTrash: NoteSheetTrashResponse = { sheets: [], workbooks: [] }

function timestamp(value: number | null | undefined, millisecondThreshold: number) {
  if (!value || !Number.isFinite(value)) return null
  return Math.abs(value) < millisecondThreshold ? value * 1000 : value
}

export async function loadTrashRows(signedIn: boolean, signal: AbortSignal): Promise<TrashRow[]> {
  const [notes, sheets] = await Promise.all([
    fetchDeletedNotes(signal),
    signedIn ? fetchNoteSheetTrash(signal) : emptySheetTrash,
  ])
  const rows: TrashRow[] = [
    ...notes.map(note => ({
      key: `note:${note.id}`, kind: 'note' as const, id: Number(note.id),
      title: note.title || '未命名文档', deletedAt: timestamp(note.deleted_at, 1_000_000_000_000),
      context: note.note_form === 'document' ? '文档' : '节点',
    })),
    ...(sheets.workbooks ?? []).map(workbook => ({
      key: `workbook:${workbook.id}`, kind: 'workbook' as const, id: workbook.id,
      title: workbook.title || '未命名工作簿', deletedAt: timestamp(workbook.deleted_at, 10_000_000_000),
      context: `${workbook.sheet_count} 个工作表`,
    })),
    ...(sheets.sheets ?? []).map(sheet => ({
      key: `sheet:${sheet.id}`, kind: 'sheet' as const, id: sheet.id,
      title: sheet.title || '未命名表格', deletedAt: timestamp(sheet.deleted_at, 10_000_000_000),
      context: sheet.workbook_items.map(item => item.title).filter(Boolean).join(' / ') || '独立工作表',
    })),
  ]
  return rows.sort((left, right) => (right.deletedAt ?? 0) - (left.deletedAt ?? 0))
}

export function formatTrashDate(value: number | null) {
  if (value === null) return '—'
  const date = new Date(value)
  const twoDigits = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${twoDigits(date.getMonth() + 1)}-${twoDigits(date.getDate())} ${twoDigits(date.getHours())}:${twoDigits(date.getMinutes())}`
}
