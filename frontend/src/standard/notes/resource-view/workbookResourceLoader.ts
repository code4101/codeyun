import { fetchNoteSheet, fetchWorkbook, getNoteSheetApiErrorStatus } from '@/api/noteSheets'
import type { WorkbookResourceRead } from '../sheets-manager/WorkbookEditor'

export async function loadSharedWorkbook(
  id: number, requested: number | null, independent: boolean, current: () => boolean,
  redirect: (type: 'workbook' | 'sheet', id: number, sheet?: number) => void,
): Promise<WorkbookResourceRead | null> {
  const attendance = () => import('@/api/attendance')
  const loadSheet = async (sheet: number, legacy: boolean) => {
    if (legacy) return (await attendance()).fetchIndependentAttendanceSheetDocumentById(sheet, { workbookId: id })
    return fetchNoteSheet(sheet, { workbookId: id, includeWorkbookContext: false })
  }
  try {
    // Each request enforces resource permissions. Prefetch only the sheet named by the link.
    const prefetch = requested ? loadSheet(requested, independent).catch(() => null) : Promise.resolve(null)
    let book = independent
      ? await (await attendance()).fetchIndependentAttendanceWorkbookById(id)
      : await fetchWorkbook(id)
    if (!current()) return null
    let legacy = independent
    if (!book && !independent) {
      book = await (await attendance()).fetchIndependentAttendanceWorkbookById(id)
      legacy = !!book
    }
    if (!current()) return null
    if (book) {
      if (book.access?.capabilities.can_read === false) return { book, independent: legacy }
      const sheets = book.sheets.filter(sheet => sheet.access?.capabilities.can_read !== false)
      const selected = sheets.find(sheet => sheet.id === requested) ?? sheets[0]
      const prefetched = await prefetch
      const initialDetail = selected && prefetched?.id === selected.id && legacy === independent
        ? prefetched : selected ? await loadSheet(selected.id, legacy).catch(() => null) : null
      return current() ? { book, independent: legacy, initialDetail } : null
    }
  } catch (error) {
    if (independent || !requested || !current()) throw error
    const status = getNoteSheetApiErrorStatus(error)
    const detail = await fetchNoteSheet(requested, { paginate: false }).catch(() => null)
    if (!current() || !detail) throw error
    if (status === 401 || status === 403) {
      redirect('sheet', requested)
      return null
    }
    const parent = detail.workbook_items.find(item => item.id !== id)?.id ?? detail.parent_workbook_id
    if (parent && parent !== id) {
      redirect('workbook', parent, requested)
      return null
    }
    throw error
  }
  if (!independent && requested && current()) {
    const detail = await fetchNoteSheet(requested, { paginate: false }).catch(() => null)
    const parent = detail?.workbook_items.find(item => item.id !== id)?.id ?? detail?.parent_workbook_id
    if (parent && parent !== id && current()) redirect('workbook', parent, requested)
  }
  return null
}
