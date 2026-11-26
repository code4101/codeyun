export type SheetPagePatchState = {
  paginationEnabled: boolean
  page: number
  pageSize: number
  rowOffset: number
  loadedRowCount: number
  rowIndexes?: number[] | null
  deletedRowIndexes?: number[] | null
}

export type SheetDraftPayload<Document> = {
  version: 1
  updatedAt: number
  sheetVersion?: number | null
  title: string
  document: Document
  pageState?: SheetPagePatchState | null
}

export function normalizeTimestampMs(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) return 0
  return numeric < 10000000000 ? numeric * 1000 : numeric
}

export function normalizePositivePageNumber(value: unknown, fallback: number) {
  const numeric = Number(value)
  return Number.isInteger(numeric) && numeric > 0 ? numeric : fallback
}

export function normalizeNonNegativeInt(value: unknown, fallback = 0) {
  const numeric = Number(value)
  return Number.isInteger(numeric) && numeric >= 0 ? numeric : fallback
}

export function normalizePaginationRowIndexes(value: unknown) {
  if (!Array.isArray(value)) return null
  return value.map(Number).filter(item => Number.isInteger(item) && item >= 0)
}

export function normalizePaginationDeletedRowIndexes(value: unknown) {
  const indexes = normalizePaginationRowIndexes(value)
  return indexes ? Array.from(new Set(indexes)).sort((left, right) => left - right) : null
}

function normalizeDraftPageState(source: unknown, current: SheetPagePatchState): SheetPagePatchState | null {
  if (!source || typeof source !== 'object') return null
  const record = source as Record<string, unknown>
  return {
    paginationEnabled: record.paginationEnabled === true,
    page: normalizePositivePageNumber(record.page, current.page),
    pageSize: normalizePositivePageNumber(record.pageSize, current.pageSize),
    rowOffset: normalizeNonNegativeInt(record.rowOffset, current.rowOffset),
    loadedRowCount: normalizeNonNegativeInt(record.loadedRowCount, current.loadedRowCount),
    rowIndexes: normalizePaginationRowIndexes(record.rowIndexes),
    deletedRowIndexes: normalizePaginationDeletedRowIndexes(record.deletedRowIndexes),
  }
}

function equalRowIndexes(left?: number[] | null, right?: number[] | null) {
  if (left == null || right == null) return left == null && right == null
  return left.length === right.length && left.every((item, index) => item === right[index])
}

/** Page coordinates must still match even when a draft contains local row deletions. */
export function isSheetDraftForPage(draft: SheetPagePatchState | null, current: SheetPagePatchState) {
  if (!draft || draft.paginationEnabled !== current.paginationEnabled) return false
  if (!current.paginationEnabled) return true
  if (draft.page !== current.page || draft.pageSize !== current.pageSize || draft.rowOffset !== current.rowOffset) return false
  const deleted = draft.deletedRowIndexes ?? []
  if (draft.loadedRowCount !== current.loadedRowCount
    && (deleted.length === 0 || draft.loadedRowCount + deleted.length !== current.loadedRowCount)) return false
  return equalRowIndexes(draft.rowIndexes, current.rowIndexes)
    || (!!deleted.length && !!draft.rowIndexes && !!current.rowIndexes
      && equalRowIndexes(normalizePaginationDeletedRowIndexes([...draft.rowIndexes, ...deleted]), current.rowIndexes))
}

export function sheetDraftKeys(sheetId: number, page: number, pageSize: number, clientId: string) {
  const legacy = `notes.sheet.${sheetId}.page.${page}.size.${pageSize}.draft.v3`
  return { legacy, scoped: `${legacy}.client.${encodeURIComponent(clientId)}` }
}

type DraftStorage = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
type DraftKeys = ReturnType<typeof sheetDraftKeys>

/** A browser can reject the storage getter, individual operations, or quota. */
export function withSheetDraftStorage<Result>(fallback: Result, operation: (storage: DraftStorage) => Result): Result {
  if (typeof window === 'undefined') return fallback
  try {
    return operation(window.localStorage)
  } catch (error) {
    console.warn('Note sheet draft storage is unavailable', error)
    return fallback
  }
}

export function readSheetDraft<Document>(
  storage: DraftStorage,
  keys: DraftKeys,
  currentPage: SheetPagePatchState,
  normalizeDocument: (source: unknown, rowOffset: number) => Document,
): SheetDraftPayload<Document> | null {
  const scoped = storage.getItem(keys.scoped)
  const legacy = scoped == null ? storage.getItem(keys.legacy) : null
  const raw = scoped ?? legacy
  if (!raw) return null

  let draft: SheetDraftPayload<Document>
  try {
    const payload = JSON.parse(raw) as Record<string, unknown>
    const pageState = normalizeDraftPageState(payload.pageState, currentPage)
    draft = {
      version: 1,
      updatedAt: normalizeTimestampMs(payload.updatedAt),
      sheetVersion: payload.sheetVersion == null ? null : Number(payload.sheetVersion),
      title: String(payload.title ?? '').trim() || '未命名表格',
      document: normalizeDocument(payload.document, pageState?.paginationEnabled ? pageState.rowOffset : 0),
      pageState,
    }
  } catch (error) {
    console.warn('Failed to restore note sheet draft', error)
    storage.removeItem(legacy == null ? keys.scoped : keys.legacy)
    return null
  }
  if (legacy != null) {
    storage.setItem(keys.scoped, legacy)
    storage.removeItem(keys.legacy)
  }
  return draft
}

export function writeSheetDraft<Document>(storage: DraftStorage, keys: DraftKeys, draft: SheetDraftPayload<Document>) {
  storage.setItem(keys.scoped, JSON.stringify(draft))
}
