import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import type { ColumnMarkerStyle, SheetViewSettings } from './sheetViewSettings'
import './sheetSettingsDialog.css'

export interface SheetSettingsDialogProps {
  initialSettings: Required<SheetViewSettings>
  showMobileDefaultView: boolean
  columnFilterSummary: string
  hiddenColumns: readonly { header: string; markerLabel: string }[]
  onSetAllColumnFilters: (enabled: boolean) => void
  onRestoreColumn: (header: string) => void
  onCancel: () => void
  onSave: (value: SheetViewSettings) => void
}

function SettingSelect<Value extends string>({ label, value, options, onChange }: {
  label: string
  value: Value
  options: readonly (readonly [Value, string])[]
  onChange: (value: Value) => void
}) {
  const id = useId()
  return <div className="sheet-settings-field-row">
    <label htmlFor={id}>{label}</label>
    <select id={id} value={value} onChange={event => {
      const option = options[event.currentTarget.selectedIndex]
      if (option) onChange(option[0])
    }}>
      {options.map(([key, text]) => <option key={key} value={key}>{text}</option>)}
    </select>
  </div>
}

export function SheetSettingsDialog({ initialSettings, showMobileDefaultView, columnFilterSummary, hiddenColumns,
  onSetAllColumnFilters, onRestoreColumn, onCancel, onSave }: SheetSettingsDialogProps) {
  const modal = useRef<HTMLDialogElement>(null)
  const startedOnBackdrop = useRef(false)
  const titleId = useId()
  const [draft, setDraft] = useState(initialSettings)
  const [pageSize, setPageSize] = useState(String(initialSettings.pagination.page_size ?? ''))
  const rowMarker = draft.show_row_numbers ? draft.row_marker_numbering : 'none'
  const columnMarker = draft.show_column_markers ? draft.column_marker_style : 'none'

  useLayoutEffect(() => {
    const element = modal.current
    if (!element) return
    element.showModal()
    element.querySelector('select')?.focus()
    return () => element.close()
  }, [])

  function changeSetting<Key extends keyof typeof draft>(key: Key, value: (typeof draft)[Key]) {
    setDraft(current => ({ ...current, [key]: value }))
  }

  function changeRowMarker(value: 'none' | 'global' | 'page') {
    setDraft(current => ({ ...current, show_row_numbers: value !== 'none',
      row_marker_numbering: value === 'none' ? current.row_marker_numbering : value }))
  }

  function changeColumnMarker(value: 'none' | ColumnMarkerStyle) {
    setDraft(current => ({ ...current, show_column_markers: value !== 'none',
      column_marker_style: value === 'none' ? current.column_marker_style : value }))
  }

  return <dialog ref={modal} className="note-sheet-settings-dialog" aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); onCancel() }}
    onPointerDown={event => { startedOnBackdrop.current = event.target === event.currentTarget }}
    onClick={event => { if (startedOnBackdrop.current && event.target === event.currentTarget) onCancel() }}>
    <form noValidate onSubmit={event => {
      event.preventDefault()
      onSave({ ...draft, pagination: { ...draft.pagination, page_size: pageSize === '' ? undefined : Number(pageSize) } })
    }}>
      <header>
        <h2 id={titleId}>设置表格</h2>
        <button type="button" className="sheet-settings-close" aria-label="关闭" onClick={onCancel}>×</button>
      </header>
      <div className="sheet-settings-fields">
        <SettingSelect label="行标" value={rowMarker} onChange={changeRowMarker}
          options={[['none', '无行标'], ['global', '数字（全局 101 / 102 / 103）'], ['page', '数字（每页 1 / 2 / 3）']]} />
        {draft.show_row_numbers && <SettingSelect label="行号起点" value={draft.row_marker_origin}
          onChange={value => changeSetting('row_marker_origin', value)}
          options={[['data', '数据首行=1'], ['sheet_zero', '表头首行=0'], ['sheet', '表头首行=1']]} />}
        <SettingSelect label="列标" value={columnMarker} onChange={changeColumnMarker}
          options={[['none', '无列标'], ['letters', '字母（A / B / C）'], ['numbers', '数字（1 / 2 / 3）']]} />
        <SettingSelect label="字段备注" value={draft.column_note_display}
          onChange={value => changeSetting('column_note_display', value)}
          options={[['none', '无'], ['hover', '悬停展示'], ['row', '备注行展示']]} />
        <SettingSelect label="表格高度" value={draft.height_mode} onChange={value => changeSetting('height_mode', value)}
          options={[['fill', '填满区域'], ['content', '贴合内容']]} />
        {showMobileDefaultView && <SettingSelect label="手机首次视图" value={draft.mobile_default_view}
          onChange={value => changeSetting('mobile_default_view', value)} options={[['sheet', '表格'], ['lookup', '速查']]} />}
        <div className="sheet-settings-field-row">
          <span>字段筛选</span>
          <div className="sheet-settings-filter-actions">
            <output aria-label="已开启字段筛选的数量">{columnFilterSummary}</output>
            <button type="button" onClick={() => onSetAllColumnFilters(true)}>全部开启</button>
            <button type="button" onClick={() => onSetAllColumnFilters(false)}>全部关闭</button>
          </div>
        </div>
        <label className="sheet-settings-pagination-toggle">
          <input type="checkbox" checked={draft.pagination.enabled === true}
            onChange={event => changeSetting('pagination', { ...draft.pagination, enabled: event.currentTarget.checked })} />
          启用分页
        </label>
        {draft.pagination.enabled && <label className="sheet-settings-field-row">
          <span>每页条目</span>
          <input type="number" min="1" max="1000" step="1" value={pageSize}
            onChange={event => setPageSize(event.currentTarget.value)} />
        </label>}
        {hiddenColumns.length > 0 && <section className="sheet-settings-hidden-fields" aria-label="已隐藏字段">
          <div>已隐藏字段</div>
          <div className="sheet-settings-hidden-actions">
            {hiddenColumns.map(({ header, markerLabel }) => <button key={header} type="button" onClick={() => onRestoreColumn(header)}>
              <span className="sheet-settings-column-marker">{markerLabel}</span> {header}{' '}
              <span className="sheet-settings-column-action">恢复</span>
            </button>)}
          </div>
        </section>}
      </div>
      <footer>
        <button type="button" onClick={onCancel}>取消</button>
        <button type="submit">保存</button>
      </footer>
    </form>
  </dialog>
}
