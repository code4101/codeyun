import type { CellMeta, ColumnSettings } from 'handsontable/settings'
import type { AttendanceOrderRow } from '@/api/attendance'
import { normalizeOrderId } from './orderDrafts'

export type InputOrderRow = {
  订单号: string
  学员名称: string
}

export type QueryOrderRow = {
  学员名称: string
  微信支付订单号: string
  商户订单号: string
  订单金额: string | number
  已返款: string | number
  剩余金额: string | number
  退款额度: string | number
  退款原因: string
}

export type RefundResultRow = {
  学员名称: string
  微信支付订单号: string
  商户订单号: string
  订单金额: string | number
  已返款: string | number
  剩余金额: string | number
  处理结果: string
}

const INPUT_TABLE_COLUMNS = ['订单号', '学员名称'] as const
const QUERY_TABLE_COLUMNS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '退款额度', '退款原因'] as const
const REFUND_TABLE_COLUMNS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '处理结果'] as const

export const INPUT_TABLE_HEADERS = ['订单号（必填，兼容微信支付单号/商户单号）', '学员名称（选填）']
export const QUERY_TABLE_HEADERS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '退款额度(默认全退)', '退款原因（推荐填）']
export const REFUND_TABLE_HEADERS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '处理结果']

const QUERY_READONLY_COLUMNS = new Set(['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额'])
const REFUND_READONLY_COLUMNS = new Set<string>(REFUND_TABLE_COLUMNS)
export const inputColumns: ColumnSettings[] = [
  { data: '订单号' },
  { data: '学员名称' },
]

export const queryColumns: ColumnSettings[] = [
  { data: '学员名称' },
  { data: '微信支付订单号' },
  { data: '商户订单号' },
  { data: '订单金额' },
  { data: '已返款' },
  { data: '剩余金额' },
  { data: '退款额度' },
  { data: '退款原因' },
]

export const refundColumns: ColumnSettings[] = [
  { data: '学员名称' },
  { data: '微信支付订单号' },
  { data: '商户订单号' },
  { data: '订单金额' },
  { data: '已返款' },
  { data: '剩余金额' },
  { data: '处理结果' },
]

export function createEmptyInputRow(): InputOrderRow {
  return {
    订单号: '',
    学员名称: '',
  }
}

function createEmptyQueryRow(): QueryOrderRow {
  return {
    学员名称: '',
    微信支付订单号: '',
    商户订单号: '',
    订单金额: '',
    已返款: '',
    剩余金额: '',
    退款额度: '',
    退款原因: '',
  }
}

function createEmptyRefundRow(): RefundResultRow {
  return {
    学员名称: '',
    微信支付订单号: '',
    商户订单号: '',
    订单金额: '',
    已返款: '',
    剩余金额: '',
    处理结果: '',
  }
}

function normalizeTextValue(value: unknown): string {
  return value == null ? '' : String(value)
}

function normalizeNumberLikeValue(value: unknown): string | number {
  if (value == null || value === '') return ''
  if (typeof value === 'number') return Number.isFinite(value) ? value : ''

  const text = String(value).trim()
  if (!text) return ''

  const numericValue = Number(text)
  return Number.isFinite(numericValue) ? numericValue : text
}

function toFiniteNumber(value: unknown): number | null {
  if (value == null || value === '') return null
  const numericValue = typeof value === 'number' ? value : Number(String(value).trim())
  return Number.isFinite(numericValue) ? numericValue : null
}

function resolveDefaultRefundAmount(refundAmount: unknown, remainingAmount: unknown): string | number {
  const normalizedRefundAmount = normalizeNumberLikeValue(refundAmount)
  const normalizedRemainingAmount = normalizeNumberLikeValue(remainingAmount)
  const remainingNumeric = toFiniteNumber(normalizedRemainingAmount)
  if (remainingNumeric == null) {
    return normalizedRefundAmount
  }

  const refundNumeric = toFiniteNumber(normalizedRefundAmount)
  if (normalizedRefundAmount === '' || refundNumeric === 0) {
    return normalizedRemainingAmount
  }

  return normalizedRefundAmount
}

function computeRemainingAmount(orderAmount: unknown, refundedAmount: unknown): string | number {
  const amount = toFiniteNumber(orderAmount)
  const refunded = toFiniteNumber(refundedAmount)
  if (amount == null || refunded == null) return ''
  return Math.max(amount - refunded, 0)
}

function isWechatFlowOrder(orderId: string): boolean {
  return /^\d{18,}$/.test(orderId)
}

export function normalizeInputRow(row?: InputOrderRow | null): InputOrderRow {
  return {
    订单号: normalizeOrderId(row?.订单号),
    学员名称: normalizeTextValue(row?.学员名称).trim(),
  }
}

export function normalizeQueryRow(row?: QueryOrderRow | null): QueryOrderRow {
  const normalized: QueryOrderRow = {
    学员名称: normalizeTextValue(row?.学员名称).trim(),
    微信支付订单号: normalizeOrderId(row?.微信支付订单号),
    商户订单号: normalizeOrderId(row?.商户订单号),
    订单金额: normalizeNumberLikeValue(row?.订单金额),
    已返款: normalizeNumberLikeValue(row?.已返款),
    剩余金额: '',
    退款额度: normalizeNumberLikeValue(row?.退款额度),
    退款原因: normalizeTextValue(row?.退款原因).trim(),
  }

  normalized.剩余金额 = computeRemainingAmount(normalized.订单金额, normalized.已返款)
  normalized.退款额度 = resolveDefaultRefundAmount(normalized.退款额度, normalized.剩余金额)
  return normalized
}

export function normalizeRefundRow(row?: RefundResultRow | null): RefundResultRow {
  const normalized: RefundResultRow = {
    学员名称: normalizeTextValue(row?.学员名称).trim(),
    微信支付订单号: normalizeOrderId(row?.微信支付订单号),
    商户订单号: normalizeOrderId(row?.商户订单号),
    订单金额: normalizeNumberLikeValue(row?.订单金额),
    已返款: normalizeNumberLikeValue(row?.已返款),
    剩余金额: '',
    处理结果: normalizeTextValue(row?.处理结果).trim(),
  }

  normalized.剩余金额 = computeRemainingAmount(normalized.订单金额, normalized.已返款)
  return normalized
}

function hasNonEmptyCell(value: unknown): boolean {
  return String(value ?? '').trim() !== ''
}

export function isMeaningfulInputRow(row: InputOrderRow): boolean {
  return INPUT_TABLE_COLUMNS.some((column) => hasNonEmptyCell(row[column]))
}

export function isMeaningfulQueryRow(row: QueryOrderRow): boolean {
  return QUERY_TABLE_COLUMNS.some((column) => hasNonEmptyCell(row[column]))
}

export function isMeaningfulRefundRow(row: RefundResultRow): boolean {
  return REFUND_TABLE_COLUMNS.some((column) => hasNonEmptyCell(row[column]))
}

export function mapInspectPayloadRow(row: InputOrderRow): AttendanceOrderRow {
  const orderId = normalizeOrderId(row.订单号)
  const isWechatId = isWechatFlowOrder(orderId)

  return {
    学员名称: row.学员名称,
    微信支付订单号: isWechatId ? orderId : '',
    商户订单号: isWechatId ? '' : orderId,
    订单金额: '',
    已返款: '',
    退款原因: '',
    退款额度: '',
    执行退款: '',
  }
}

export function mapQueryRowFromBackend(row: AttendanceOrderRow): QueryOrderRow {
  return normalizeQueryRow({
    学员名称: normalizeTextValue(row.学员名称),
    微信支付订单号: normalizeTextValue(row.微信支付订单号),
    商户订单号: normalizeTextValue(row.商户订单号),
    订单金额: normalizeNumberLikeValue(row.订单金额),
    已返款: normalizeNumberLikeValue(row.已返款),
    剩余金额: '',
    退款额度: normalizeNumberLikeValue(row.退款额度),
    退款原因: normalizeTextValue(row.退款原因),
  })
}

export function mapRefundRowFromBackend(row: AttendanceOrderRow): RefundResultRow {
  const fallbackResult = typeof row.订单金额 === 'string' && toFiniteNumber(row.订单金额) == null
    ? row.订单金额
    : ''

  return normalizeRefundRow({
    学员名称: normalizeTextValue(row.学员名称),
    微信支付订单号: normalizeTextValue(row.微信支付订单号),
    商户订单号: normalizeTextValue(row.商户订单号),
    订单金额: normalizeNumberLikeValue(row.订单金额),
    已返款: normalizeNumberLikeValue(row.已返款),
    剩余金额: '',
    处理结果: normalizeTextValue(row.执行退款 || fallbackResult),
  })
}

export function mapRefundPayloadRow(row: QueryOrderRow): AttendanceOrderRow {
  return {
    学员名称: row.学员名称,
    微信支付订单号: normalizeOrderId(row.微信支付订单号),
    商户订单号: normalizeOrderId(row.商户订单号),
    订单金额: row.订单金额,
    已返款: row.已返款,
    退款原因: row.退款原因,
    退款额度: row.退款额度,
    执行退款: '',
  }
}

export function validateRefundRows(rows: QueryOrderRow[]): string | null {
  for (const row of rows) {
    const orderAmount = toFiniteNumber(row.订单金额)
    const refundedAmount = toFiniteNumber(row.已返款)
    if (orderAmount == null || refundedAmount == null) {
      return '查询结果里有未成功识别的订单，不能直接执行退款'
    }

    if (row.退款额度 !== '') {
      const refundAmount = toFiniteNumber(row.退款额度)
      if (refundAmount == null) {
        return '退款额度必须是数字'
      }
    }
  }

  return null
}

export function queryCells(_row: number, _column: number, prop: string | number): CellMeta {
  const cellProperties: CellMeta = {}
  if (QUERY_READONLY_COLUMNS.has(String(prop))) {
    cellProperties.readOnly = true
    cellProperties.className = 'htDimmed hot-readonly-cell'
  }
  return cellProperties
}

export function refundCells(_row: number, _column: number, prop: string | number): CellMeta {
  const cellProperties: CellMeta = {}
  if (REFUND_READONLY_COLUMNS.has(String(prop))) {
    cellProperties.readOnly = true
    cellProperties.className = 'htDimmed hot-readonly-cell'
  }
  return cellProperties
}
