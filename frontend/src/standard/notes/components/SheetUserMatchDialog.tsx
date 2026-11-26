import React from 'react'
import { WorkbookDialog } from '../sheets-manager/WorkbookControls'
import './sheetUserMatchDialog.css'

export interface SheetUserMatchDialogProps {
  browserFallback: boolean
  running: boolean
  starting: boolean
  status: string
  error: string
  changeFallback: (value: boolean) => void
  start: (forceRestart: boolean) => void
  close: () => void
}

export function SheetUserMatchDialog({
  browserFallback, running, starting, status, error, changeFallback, start, close,
}: SheetUserMatchDialogProps) {
  return <WorkbookDialog title="更新用户匹配" className="sheet-user-match-dialog" busy={starting} close={close}
    dismissOnBackdrop onSubmit={event => event.preventDefault()}>
    <label className="sheet-user-match-option">
      <input type="checkbox" checked={browserFallback} disabled={starting || running}
        onChange={event => changeFallback(event.currentTarget.checked)} onKeyDown={event => event.stopPropagation()} />
      未命中时回查小鹅通
    </label>
    <p className="sheet-user-match-hint">先查本地用户库。启用回查时，会使用本机的小鹅通登录状态。</p>
    {status && <p role="status" className="sheet-user-match-status">{status}</p>}
    {error && <p role="alert" className="sheet-user-match-error">{error}</p>}
    <footer>
      <button type="button" disabled={starting} onClick={close}>{running ? '关闭' : '取消'}</button>
      <button type="button" disabled={starting} aria-busy={starting}
        className={running ? 'sheet-user-match-restart' : 'sheet-user-match-start'} onClick={() => start(running)}>
        {starting ? '正在启动…' : running ? '强制重启' : '开始匹配'}
      </button>
    </footer>
  </WorkbookDialog>
}
