import React from 'react'
import './readerDockLayout.css'

export function ReaderStatus({ message, error = false, onRetry }: { message: string; error?: boolean; onRetry?: () => void }) {
  return <div className={`reader-status${error ? ' is-error' : ''}`} role={error ? 'alert' : 'status'}>
    <span>{message}</span>
    {onRetry && <button type="button" onClick={onRetry}>重试</button>}
  </div>
}
