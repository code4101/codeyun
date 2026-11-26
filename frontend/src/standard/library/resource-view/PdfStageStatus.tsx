import React from 'react'
import './pdfReaderControls.css'

export type PdfStageStatusKind = 'loading' | 'error' | 'preview'

export function PdfStageStatus({ kind, message, busy, onRetry }: {
  kind: PdfStageStatusKind; message: string; busy?: boolean; onRetry?: () => void
}) {
  return <div className={`pdf-stage-status is-${kind}`} role={kind === 'error' ? 'alert' : 'status'} aria-busy={busy || undefined}>
    <span>{message}</span>
    {onRetry && <button type="button" disabled={busy} onClick={onRetry}>
      {kind === 'preview' ? '重新加载原文件' : '重新加载'}
    </button>}
  </div>
}
