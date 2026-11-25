import type { AttendanceOrderRefundDetailItem, AttendanceOrderRefundDetailSummary } from '@/api/attendance'

export interface DetailDraft {
  orderId: string
  searched: boolean
  summary: AttendanceOrderRefundDetailSummary | null
  rows: AttendanceOrderRefundDetailItem[]
}

export const EMPTY_DETAIL_DRAFT: DetailDraft = { orderId: '', searched: false, summary: null, rows: [] }

export function normalizeOrderId(value: unknown): string {
  return String(value ?? '').replace(/^`+/, '').trim()
}

export function formatMoney(value: number | string | null | undefined): string {
  const numeric = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(numeric) ? numeric.toFixed(2) : '-'
}

export function detailDraftKey(user: { id?: number; username?: string } | null): string | null {
  const prefix = 'attendance.order-detail.v1:detail'
  if (typeof user?.id === 'number' && Number.isFinite(user.id)) return `${prefix}:user:${user.id}`
  const username = user?.username?.trim()
  return username ? `${prefix}:username:${username}` : null
}

function normalizeSummary(value: unknown): AttendanceOrderRefundDetailSummary | null {
  if (!value || typeof value !== 'object') return null
  const summary = value as Partial<AttendanceOrderRefundDetailSummary>
  return {
    order_id: normalizeOrderId(summary.order_id),
    matched_order_id: normalizeOrderId(summary.matched_order_id),
    query_type: summary.query_type || 'auto',
    row_count: Math.max(0, Number(summary.row_count || 0)),
    refund_amount_total: Number(summary.refund_amount_total || 0),
    wechat_order_id: normalizeOrderId(summary.wechat_order_id),
    merchant_order_id: normalizeOrderId(summary.merchant_order_id),
    refund_statuses: Array.isArray(summary.refund_statuses)
      ? summary.refund_statuses.filter(item => typeof item === 'string' && !!item.trim())
      : [],
  }
}

function normalizeRows(value: unknown): AttendanceOrderRefundDetailItem[] {
  if (!Array.isArray(value)) return []
  return value.filter(row => row && typeof row === 'object').map(row => ({
    wechat_order_id: normalizeOrderId(row.wechat_order_id),
    merchant_order_id: normalizeOrderId(row.merchant_order_id),
    refund_id: normalizeOrderId(row.refund_id),
    refund_amount: Number(row.refund_amount || 0),
    refund_status: String(row.refund_status ?? '').trim(),
    applicant: String(row.applicant ?? '').trim(),
    submitted_at: String(row.submitted_at ?? '').trim(),
    completed_at: String(row.completed_at ?? '').trim(),
  }))
}

export function restoreDetailDraft(key: string | null): DetailDraft {
  if (!key) return EMPTY_DETAIL_DRAFT
  try {
    const raw = localStorage.getItem(key)
    if (!raw) return EMPTY_DETAIL_DRAFT
    let parsed: Partial<DetailDraft> | null
    try { parsed = JSON.parse(raw) } catch { parsed = null }
    // The original editor also stored a plain order number before the structured draft.
    if (!parsed || typeof parsed !== 'object') return { ...EMPTY_DETAIL_DRAFT, orderId: normalizeOrderId(raw) }
    const summary = normalizeSummary(parsed.summary)
    const rows = normalizeRows(parsed.rows)
    return { orderId: normalizeOrderId(parsed.orderId), searched: Boolean(parsed.searched || summary || rows.length), summary, rows }
  } catch {
    return EMPTY_DETAIL_DRAFT
  }
}

export function persistDetailDraft(key: string | null, draft: DetailDraft) {
  if (!key) return
  const orderId = normalizeOrderId(draft.orderId)
  try {
    if (orderId || draft.searched || draft.summary || draft.rows.length) localStorage.setItem(key, JSON.stringify({ ...draft, orderId }))
    else localStorage.removeItem(key)
  } catch { /* The lookup remains usable when browser storage is unavailable. */ }
}
