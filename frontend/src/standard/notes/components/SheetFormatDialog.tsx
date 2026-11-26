import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import { StandardColorPicker } from '@/features/color-tools/components/StandardColorPicker'
import { WorkbookDialog } from '../sheets-manager/WorkbookControls'
import { WorkbookScroll } from '../sheets-manager/WorkbookDock'
import './sheetFormatDialog.css'

export type SheetFormatOption = { value: string; label: string }
type ChoiceField = { kind: 'select'; label: string; value: string; options: readonly SheetFormatOption[]; mixed?: boolean; change: (value: string) => void }
type CheckboxField = { kind: 'checkbox'; label: string; checked: boolean; mixed?: boolean; change: (checked: boolean) => void }
type TextField = { kind: 'text'; label: string; value: string; presets: 'date' | 'percent'; change: (value: string) => void }
type NumberField = { kind: 'number'; label: string; value: number | null | undefined; min?: number; max: number; change: (value: number | null) => void; clear?: () => void }
type ColorField = { kind: 'color'; label: string; value: string; pickerValue: string; change: (value: string) => void; clear: () => void }

export type SheetFormatRow = { label: string; status?: string; fields: readonly (ChoiceField | CheckboxField | TextField | NumberField | ColorField)[] }
export interface SheetFormatDialogProps {
  title: string
  sections: readonly { title?: string; rows: readonly SheetFormatRow[] }[]
  close: () => void
  save: () => void
  batch?: boolean
  clear?: () => void
}

const displayFormats = {
  date: [
    ['yyyy/m/d', '年月日（2025/1/6）'],
    ['m/d', '月日（1/6）'],
    ['yyyy-mm-dd', '标准日期（2025-01-06）'],
    ['mm/dd', '补零月日（01/06）'],
    ['case(is_current_year, "mm/dd", "yyyy/mm/dd")', '智能月日（今年01/06，否则2025/01/06）'],
    ['case(is_current_year, "mm/dd hh:mm", "yyyy/mm/dd hh:mm")', '智能月日到分钟'],
    ['m月d日', '中文月日（1月6日）'],
  ],
  percent: [['0%', '整数百分比（30%）'], ['0.0%', '一位小数（29.6%）'], ['0.00%', '两位小数（29.58%）']],
} as const

function Choice({ field }: { field: ChoiceField }) {
  const hasValue = field.options.some(option => option.value === field.value)
  return <select aria-label={field.label} value={field.mixed || !hasValue ? '__unset' : field.value}
    onChange={event => field.change(event.currentTarget.value)} onKeyDown={event => event.stopPropagation()}>
    {(field.mixed || !hasValue) && <option value="__unset" disabled>多个值</option>}
    {field.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
  </select>
}

function Checkbox({ field }: { field: CheckboxField }) {
  const input = useRef<HTMLInputElement>(null)
  useLayoutEffect(() => { if (input.current) input.current.indeterminate = !!field.mixed }, [field.mixed])
  return <label className="sheet-format-checkbox">
    <input type="checkbox" ref={input} checked={field.checked} onChange={event => field.change(event.currentTarget.checked)}
      onKeyDown={event => event.stopPropagation()} />
    {field.label}
    {field.mixed && <span className="sheet-format-state">多个值</span>}
  </label>
}

function NumberInput({ field }: { field: NumberField }) {
  const [draft, setDraft] = useState(() => String(field.value ?? ''))
  useLayoutEffect(() => { setDraft(String(field.value ?? '')) }, [field.value])
  return <>
    <input type="number" aria-label={field.label} placeholder="多个值" min={field.min} max={field.max} step={1}
      value={draft} onChange={event => setDraft(event.currentTarget.value)} onKeyDown={event => event.stopPropagation()}
      onBlur={event => {
        const input = event.currentTarget
        if (input.validity.badInput || draft === String(field.value ?? '')) return
        const numeric = input.valueAsNumber
        const value = Number.isFinite(numeric) ? Math.max(field.min ?? -Infinity, Math.min(field.max, numeric)) : null
        field.change(value)
        setDraft(String(value ?? ''))
      }} />
    <span className="sheet-format-unit">px</span>
    {field.clear && <button type="button" aria-label={`清除${field.label}`} onClick={() => {
      setDraft(String(field.value ?? ''))
      field.clear?.()
    }}>清除</button>}
  </>
}

function TextInput({ field }: { field: TextField }) {
  const [draft, setDraft] = useState(field.value)
  const listId = useId()
  useLayoutEffect(() => { setDraft(field.value) }, [field.value])
  return <>
    <input type="text" list={listId} aria-label={field.label} placeholder="输入或选择格式" value={draft}
      onChange={event => { setDraft(event.currentTarget.value); field.change(event.currentTarget.value) }}
      onKeyDown={event => event.stopPropagation()} />
    <datalist id={listId}>
      {displayFormats[field.presets].map(([value, label]) => <option key={value} value={value} label={label} />)}
    </datalist>
  </>
}

function ColorInput({ field }: { field: ColorField }) {
  const [draft, setDraft] = useState(field.value)
  useLayoutEffect(() => { setDraft(field.value) }, [field.value])
  return <>
    <StandardColorPicker label={`选择${field.label}`} value={field.pickerValue} onChange={field.change}>
      <span className={`sheet-format-swatch${field.value ? '' : ' is-inherited'}`}
        style={{ backgroundColor: field.value || undefined }} />
    </StandardColorPicker>
    <input type="text" aria-label={field.label} placeholder="保持原值" value={draft}
      onChange={event => setDraft(event.currentTarget.value)} onKeyDown={event => event.stopPropagation()}
      onBlur={() => { if (draft !== field.value) field.change(draft) }} />
    <button type="button" aria-label={`清除${field.label}`} onClick={() => { setDraft(''); field.clear() }}>清除</button>
  </>
}

export function SheetFormatDialog({ title, sections, close, save, batch = false, clear }: SheetFormatDialogProps) {
  return <WorkbookDialog title={title} className="sheet-format-dialog" close={close} busy={false} dismissOnBackdrop
    onSubmit={event => {
      event.preventDefault()
      const focused = document.activeElement
      if (focused instanceof HTMLInputElement && event.currentTarget.contains(focused)) focused.blur()
      save()
    }}>
    <WorkbookScroll className="sheet-format-scroll">
      {batch && <p className="sheet-format-hint">批量保存只覆盖本次修改的设置。</p>}
      {sections.map((section, index) => <section className="sheet-format-section" key={section.title ?? index}>
        {section.title && <h3>{section.title}</h3>}
        {section.rows.map(row => <div className="sheet-format-row" key={row.label}>
          {row.label && <span className="sheet-format-label">
            {row.label}
            {row.status && <small className="sheet-format-state">{row.status}</small>}
          </span>}
          <div className="sheet-format-fields">
            {row.fields.map(field => {
              switch (field.kind) {
                case 'select': return <Choice key={field.label} field={field} />
                case 'checkbox': return <Checkbox key={field.label} field={field} />
                case 'text': return <TextInput key={field.label} field={field} />
                case 'number': return <NumberInput key={field.label} field={field} />
                case 'color': return <ColorInput key={field.label} field={field} />
              }
            })}
          </div>
        </div>)}
      </section>)}
    </WorkbookScroll>
    <footer>
      {clear && <button type="button" onClick={clear}>清除格式</button>}
      <button type="button" onClick={close}>取消</button>
      <button type="submit" className="sheet-format-save">保存</button>
    </footer>
  </WorkbookDialog>
}
