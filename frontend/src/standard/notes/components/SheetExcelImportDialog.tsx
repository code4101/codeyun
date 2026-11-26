import React, { useState } from 'react'
import type { NoteSheetExcelImportMode } from '@/api/noteSheets'
import { WorkbookDialog } from '../sheets-manager/WorkbookControls'
import './sheetExcelImportDialog.css'

export interface SheetExcelImportDialogProps {
  canReset: boolean
  canSync: boolean
  running: NoteSheetExcelImportMode | null
  error: string
  close: () => void
  clearError: () => void
  submit: (mode: NoteSheetExcelImportMode, file: File, instruction: string) => void
}

const actions = [
  ['reset', '清空原表数据后导入新表数据'],
  ['sync', '按名单同步并保留已有信息'],
  ['append', '添加新表数据'],
] as const

export function SheetExcelImportDialog({ canReset, canSync, running, error, close, clearError, submit }: SheetExcelImportDialogProps) {
  const [file, setFile] = useState<File | null>(null)
  const [instruction, setInstruction] = useState('')
  return <WorkbookDialog title="导入 Excel" className="sheet-excel-import-dialog" close={close} busy={running !== null}
    dismissOnBackdrop onSubmit={event => event.preventDefault()}>
    <div className="sheet-excel-import-fields" aria-busy={running !== null} onKeyDown={event => event.stopPropagation()}>
      <input type="file" aria-label="Excel 文件" accept=".xlsx,.xlsm,.xltx,.xltm" disabled={running !== null}
        onChange={event => {
          setFile(event.currentTarget.files?.[0] ?? null)
          clearError()
        }} />
      <label>
        补充说明
        <textarea rows={4} value={instruction} disabled={running !== null}
          placeholder="例如：只导入报名学员；日志批阅师资不要导入"
          onChange={event => { setInstruction(event.currentTarget.value); clearError() }} />
      </label>
    </div>
    {error && <p className="sheet-excel-import-error" role="alert">{error}</p>}
    {running && <p className="sheet-excel-import-status" role="status">正在导入…</p>}
    <footer>
      <button type="button" disabled={running !== null} onClick={close}>取消</button>
      {actions.filter(([mode]) => mode === 'append' || (mode === 'reset' ? canReset : canSync)).map(([mode, label]) => (
        <button key={mode} type="button" className={`sheet-excel-import-${mode}`}
          disabled={!file || running !== null} onClick={() => { if (file) submit(mode, file, instruction) }}>{label}</button>
      ))}
    </footer>
  </WorkbookDialog>
}
