import type { FreebillCategoryPathItem, FreebillRecord, FreebillStandardDirection } from '@/api/freebill'

export type RecordManualOverrideField = {
  key: string
  label: string
  mode: 'text' | 'number' | 'direction' | 'nature'
}

export const RECORD_MANUAL_OVERRIDE_FIELDS: readonly RecordManualOverrideField[] = [
  { key: 'standard_nature', label: '类型', mode: 'nature' },
  { key: 'create_time', label: '交易时间', mode: 'text' },
  { key: 'standard_direction', label: '收支', mode: 'direction' },
  { key: 'source', label: '来源', mode: 'text' },
  { key: 'type', label: '分类', mode: 'text' },
  { key: 'amount', label: '金额', mode: 'number' },
  { key: 'counterparty', label: '交易对方', mode: 'text' },
  { key: 'status', label: '状态', mode: 'text' },
  { key: 'product_name', label: '商品', mode: 'text' },
  { key: 'pay_time', label: '付款时间', mode: 'text' },
  { key: 'remark', label: '备注', mode: 'text' },
  { key: 'modify_time', label: '修改时间', mode: 'text' },
  { key: 'location', label: '交易来源地', mode: 'text' },
  { key: 'fund_status', label: '资金状态', mode: 'text' },
  { key: 'service_fee', label: '服务费', mode: 'number' },
  { key: 'refund_amount', label: '退款金额', mode: 'number' },
  { key: 'account_no', label: '账号', mode: 'text' },
  { key: 'currency', label: '币种', mode: 'text' },
  { key: 'cash_type', label: '钞汇', mode: 'text' },
  { key: 'account_balance', label: '账户余额', mode: 'number' },
  { key: 'raw_sequence', label: '原始序号', mode: 'text' },
]

export function normalizeRecordEditValue(value: unknown, mode: RecordManualOverrideField['mode']) {
  if (mode === 'number') {
    if (value === null || value === undefined || String(value).trim() === '') return null
    const number = Number(value)
    return Number.isFinite(number) ? number : null
  }
  return String(value ?? '').trim()
}

function isSameRecordEditValue(
  left: unknown,
  right: unknown,
  mode: RecordManualOverrideField['mode'],
) {
  if (mode === 'number') {
    const leftNumber = normalizeRecordEditValue(left, mode)
    const rightNumber = normalizeRecordEditValue(right, mode)
    return leftNumber === rightNumber
  }
  return String(left ?? '').trim() === String(right ?? '').trim()
}


export const FREEBILL_INTERPRET_DIRECTIONS: readonly FreebillStandardDirection[] = ['支出', '收支', '收入']

export type ManualOverrideValues = Record<string, string | number | null>
export type ManualOverrideFlags = Record<string, boolean>

function recordField(record: FreebillRecord, field: string) {
  return (record as unknown as Record<string, unknown>)[field]
}

export function createRecordEditValues(record: FreebillRecord): ManualOverrideValues {
  return Object.fromEntries(RECORD_MANUAL_OVERRIDE_FIELDS.map(({ key, mode }) => [
    key, normalizeRecordEditValue(recordField(record, key), mode),
  ]))
}

export function createBranchEditValues(path: readonly FreebillCategoryPathItem[]): ManualOverrideValues {
  const defaults = new Map<string, string>()
  for (const { dimension, value } of path) {
    if (dimension === 'standard_direction' || dimension === 'standard_nature' || dimension === 'type' || dimension === 'counterparty') {
      defaults.set(dimension, value)
    }
  }
  return Object.fromEntries(RECORD_MANUAL_OVERRIDE_FIELDS.map(({ key, mode }) => [
    key, mode === 'number' ? null : defaults.get(key) ?? '',
  ]))
}

export function buildRecordManualOverrides(record: FreebillRecord, values: ManualOverrideValues, touched: ManualOverrideFlags) {
  const overrides: ManualOverrideValues = {}
  for (const { key, mode } of RECORD_MANUAL_OVERRIDE_FIELDS) {
    const value = normalizeRecordEditValue(values[key], mode)
    const raw = record.raw_values && Object.prototype.hasOwnProperty.call(record.raw_values, key) ? record.raw_values[key] : recordField(record, key)
    // Direction and nature can explicitly pin an interpretation even if their current value equals the raw value.
    const pinned = (key === 'standard_direction' || key === 'standard_nature')
      && (touched[key] || (record.manual_overrides && Object.prototype.hasOwnProperty.call(record.manual_overrides, key)))
    if (pinned || !isSameRecordEditValue(value, raw, mode)) overrides[key] = value
  }
  return overrides
}

export function buildBranchManualOverrides(values: ManualOverrideValues, enabled: ManualOverrideFlags) {
  const overrides: ManualOverrideValues = {}
  for (const { key, mode } of RECORD_MANUAL_OVERRIDE_FIELDS) {
    if (!enabled[key]) continue
    const value = normalizeRecordEditValue(values[key], mode)
    if (mode === 'number' && value === null) continue
    overrides[key] = value
  }
  return overrides
}
