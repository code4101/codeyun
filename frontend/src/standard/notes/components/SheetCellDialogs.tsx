import React, { useId, useRef, useState } from 'react'
import { WorkbookDialog } from '../sheets-manager/WorkbookControls'
import './sheetCellDialogs.css'

export interface SheetCellLinkDialogProps {
  initialUrl: string
  save: (url: string) => string | void
  close: () => void
}

export function SheetCellLinkDialog({ initialUrl, save, close }: SheetCellLinkDialogProps) {
  const [url, setUrl] = useState(initialUrl)
  const [error, setError] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const errorId = useId()
  function change(value: string) {
    setUrl(value)
    setError('')
  }

  return <WorkbookDialog title="设置超链接" className="sheet-link-dialog" close={close} busy={false}
    dismissOnBackdrop onSubmit={event => {
      event.preventDefault()
      setError(save(url) ?? '')
    }}>
    <div className="sheet-link-input">
      <input ref={input} autoFocus aria-label="链接地址" inputMode="url" autoComplete="off" placeholder="https://..."
        aria-invalid={!!error} aria-describedby={error ? errorId : undefined}
        value={url} onChange={event => change(event.currentTarget.value)} onKeyDown={event => {
          if (event.key === 'Escape') return
          event.stopPropagation()
          if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
          event.preventDefault()
          setError(save(url) ?? '')
        }} />
      {url && <button type="button" aria-label="清空链接" onClick={() => {
        change('')
        input.current?.focus()
      }}>×</button>}
    </div>
    {error && <p id={errorId} role="alert" className="sheet-cell-dialog-error">{error}</p>}
    <footer>
      <button type="button" onClick={close}>取消</button>
      <button type="submit" className="sheet-cell-dialog-save">保存</button>
    </footer>
  </WorkbookDialog>
}

