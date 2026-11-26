import React, { useId, useRef, useState } from 'react'
import type { FreebillCategoryPathItem, FreebillRecord } from '@/api/freebill'
import { formatCategoryDetailTime } from './FreebillCategories'
import { FREEBILL_TREND_NATURES } from './trendPresentation'
import {
  buildBranchManualOverrides,
  buildRecordManualOverrides,
  createBranchEditValues,
  createRecordEditValues,
  FREEBILL_INTERPRET_DIRECTIONS,
  normalizeRecordEditValue,
  RECORD_MANUAL_OVERRIDE_FIELDS,
  type ManualOverrideFlags,
  type ManualOverrideValues,
} from './freebillManualOverrides'
import { FreebillDialog } from './FreebillDialog'
import './freebillRecordEditor.css'

interface EditorActions {
  saving: boolean
  close: () => void
  save: (overrides: ManualOverrideValues, dialog: HTMLDialogElement) => void
}

export type FreebillRecordEditorView = EditorActions & (
  | { kind: 'record'; record: FreebillRecord; clear: (dialog: HTMLDialogElement) => void }
  | { kind: 'branch'; path: readonly FreebillCategoryPathItem[]; label: string; count: string }
)

function NumberEditor({ id, label, value, precision, disabled, change }: {
  id: string
  label?: string
  value: string | number | null
  precision?: number
  disabled: boolean
  change: (value: number | null) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const parsed = normalizeRecordEditValue(value, 'number') as number | null
  const display = draft ?? (parsed === null ? '' : precision === undefined ? String(parsed) : parsed.toFixed(precision))

  function commit(text: string) {
    const number = normalizeRecordEditValue(text, 'number') as number | null
    if (number === null || precision === undefined) {
      change(number)
      return
    }
    // Keep the previous input-number behavior for currency half-cent values.
    const decimal = String(number)
    const fractionalDigits = decimal.split('.')[1]?.length ?? 0
    const adjusted = fractionalDigits > precision && decimal.endsWith('5')
      ? Number(`${decimal.slice(0, -1)}6`) : number
    change(Number(adjusted.toFixed(precision)))
  }

  function step(direction: 1 | -1) {
    const number = Number(display) || 0
    if ((direction > 0 && number >= Number.MAX_SAFE_INTEGER) ||
      (direction < 0 && number <= Number.MIN_SAFE_INTEGER)) return
    const places = precision ?? (String(number).split('.')[1]?.length ?? 0)
    commit((number + direction).toFixed(places))
    setDraft(null)
  }

  return <div className="freebill-record-number">
    <input id={id} aria-label={label} inputMode="decimal" role="spinbutton" aria-valuenow={parsed ?? undefined} disabled={disabled}
      value={display} onChange={event => {
        setDraft(event.currentTarget.value)
        commit(event.currentTarget.value)
      }} onBlur={() => setDraft(null)} onKeyDown={event => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        event.preventDefault()
        step(event.key === 'ArrowUp' ? 1 : -1)
      }} />
    <div className="freebill-record-steppers">
      <button type="button" aria-label="增加" tabIndex={-1} disabled={disabled}
        onMouseDown={event => event.preventDefault()} onClick={() => step(1)} />
      <button type="button" aria-label="减少" tabIndex={-1} disabled={disabled}
        onMouseDown={event => event.preventDefault()} onClick={() => step(-1)} />
    </div>
  </div>
}

export function FreebillRecordEditor({ view }: { view: FreebillRecordEditorView }) {
  const [values, setValues] = useState(() => view.kind === 'record'
    ? createRecordEditValues(view.record) : createBranchEditValues(view.path))
  const [enabled, setEnabled] = useState<ManualOverrideFlags>({})
  const touched = useRef<ManualOverrideFlags>({})
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()
  const batch = view.kind === 'branch'
  const title = batch ? '批量修改分支明细' : '人工修改账单明细'
  function change(key: string, value: string | number | null) {
    touched.current[key] = true
    setValues(current => ({ ...current, [key]: value }))
  }

  function save() {
    if (!dialog.current || view.saving) return
    const overrides = view.kind === 'record'
      ? buildRecordManualOverrides(view.record, values, touched.current) : buildBranchManualOverrides(values, enabled)
    view.save(overrides, dialog.current)
  }

  return <FreebillDialog title={title} close={view.close} dialogRef={dialog} footer={
    <footer className="freebill-record-footer">
      {view.kind === 'record' && <button type="button" className="freebill-record-clear"
        disabled={view.saving || !view.record.has_record_override} onClick={() => { if (dialog.current) view.clear(dialog.current) }}>清除人工修改</button>}
      <button type="button" className="freebill-record-cancel" onClick={view.close}>取消</button>
      <button type="button" className="freebill-record-save" disabled={view.saving} aria-busy={view.saving} onClick={save}>
        {view.saving && <span className="freebill-record-spinner" aria-hidden="true" />}{batch ? '批量保存' : '保存'}
      </button>
    </footer>
  }>
    <div className="freebill-record-meta">
      {view.kind === 'record' ? <><span>{view.record.trade_no}</span><span>{formatCategoryDetailTime(view.record.create_time)}</span></>
        : <><span>{view.label}</span><span>约 {view.count} 条</span></>}
    </div>
    <div className={`freebill-record-grid${batch ? ' is-batch' : ''}`}>
      {RECORD_MANUAL_OVERRIDE_FIELDS.map(({ key, label, mode }) => {
        const fieldId = `${id}-${key}`
        const disabled = batch && !enabled[key]
        const value = values[key] ?? ''
        const options = mode === 'direction' ? FREEBILL_INTERPRET_DIRECTIONS : mode === 'nature' ? FREEBILL_TREND_NATURES : null
        return <div key={key} className="freebill-record-field">
          {batch ? <label className="freebill-record-check">
            <input type="checkbox" aria-label={`修改${label}`} checked={Boolean(enabled[key])} onChange={event => {
              const checked = event.currentTarget.checked
              setEnabled(current => ({ ...current, [key]: checked }))
            }} />{label}
          </label> : <label htmlFor={fieldId}>{label}</label>}
          {options ? <div className="freebill-record-select">
            <select id={fieldId} aria-label={batch ? label : undefined} disabled={disabled} value={String(value)}
              onChange={event => change(key, event.currentTarget.value)}>
              {!options.some(option => option === value) && <option value={String(value)} disabled>{value || 'Select'}</option>}
              {options.map(option => <option key={option}>{option}</option>)}
            </select>
          </div> : mode === 'number' ? <NumberEditor id={fieldId} label={batch ? label : undefined} value={value} disabled={disabled}
            precision={key === 'amount' || key === 'account_balance' ? 2 : undefined} change={number => change(key, number)} />
            : <input id={fieldId} aria-label={batch ? label : undefined} value={value} disabled={disabled}
              onChange={event => change(key, event.currentTarget.value)} />}
        </div>
      })}
    </div>
  </FreebillDialog>
}

