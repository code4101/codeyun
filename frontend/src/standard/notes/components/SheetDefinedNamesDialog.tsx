import React, { useState } from 'react'
import { WorkbookDialog } from '../sheets-manager/WorkbookControls'
import { WorkbookScroll } from '../sheets-manager/WorkbookDock'
import type { DefinedNameDraftRow, DefinedNameScopeKey } from './sheetDefinedNames'
import './sheetDefinedNamesDialog.css'

type RowUpdate = Partial<Omit<DefinedNameDraftRow, 'key'>>
type ScopeOption = { value: DefinedNameScopeKey; label: string }

export interface SheetDefinedNamesDialogProps {
  rows: readonly DefinedNameDraftRow[]
  scopes: readonly ScopeOption[]
  loading: boolean
  saving: boolean
  loadFailed: boolean
  error: string
  add: () => void
  change: (key: string, update: RowUpdate) => void
  remove: (key: string) => void
  retry: () => void
  save: () => void
  close: () => void
}

const fields = [
  ['name', '名称', 'period_index'], ['formula', '公式', '=1'], ['comment', '备注', ''],
] as const

function NameRow({ row, scopes, change, remove }: {
  row: DefinedNameDraftRow
  scopes: readonly ScopeOption[]
  change: (key: string, update: RowUpdate) => void
  remove: (key: string) => void
}) {
  const [draft, setDraft] = useState(row)
  function update(patch: RowUpdate) {
    setDraft(current => ({ ...current, ...patch }))
    change(row.key, patch)
  }
  return <div className="sheet-defined-names-row">
    <select aria-label="作用域" value={draft.scopeKey} onChange={event => {
      const scope = scopes.find(item => item.value === event.currentTarget.value)
      if (scope) update({ scopeKey: scope.value })
    }}>
      {scopes.map(scope => <option key={scope.value} value={scope.value}>{scope.label}</option>)}
    </select>
    {fields.map(([id, label, placeholder]) => <input key={id} aria-label={label} value={draft[id]}
      placeholder={placeholder} onChange={event => update({ [id]: event.currentTarget.value })} />)}
    <button type="button" className="sheet-defined-names-remove" aria-label="删除名称"
      onClick={() => remove(row.key)}>−</button>
  </div>
}

export function SheetDefinedNamesDialog({
  rows, scopes, loading, saving, loadFailed, error, add, change, remove, retry, save, close,
}: SheetDefinedNamesDialogProps) {
  const editable = !loading && !loadFailed
  return <WorkbookDialog title="名称管理器" className="sheet-defined-names-dialog" close={close} busy={saving}
    dismissOnBackdrop onSubmit={event => event.preventDefault()}>
    {error && <p className="sheet-defined-names-error" role="alert">{error}</p>}
    {loading && <p className="sheet-defined-names-empty" role="status">正在加载名称…</p>}
    {editable && <fieldset disabled={saving} className="sheet-defined-names-fields">
      <div className="sheet-defined-names-toolbar">
        <button type="button" aria-label="新增名称" title="新增名称" disabled={!scopes.length} onClick={add}>+</button>
      </div>
      <WorkbookScroll className="sheet-defined-names-list">
        <div className="sheet-defined-names-header" aria-hidden="true">
          <span>作用域</span><span>名称</span><span>公式</span><span>备注</span>
        </div>
        {rows.map(row => <NameRow key={row.key} row={row} scopes={scopes} change={change} remove={remove} />)}
        {!rows.length && <div className="sheet-defined-names-empty">暂无名称</div>}
      </WorkbookScroll>
    </fieldset>}
    <footer>
      <button type="button" disabled={saving} onClick={close}>取消</button>
      {loadFailed && <button type="button" onClick={retry}>重试</button>}
      {editable && <button type="button" disabled={saving} onClick={save}>{saving ? '正在保存…' : '保存'}</button>}
    </footer>
  </WorkbookDialog>
}
