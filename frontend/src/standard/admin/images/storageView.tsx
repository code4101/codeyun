import React, { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { formatCompactSignificant } from '@/utils/numberFormat'

export function formatSize(bytes: number) {
  if (!Number.isFinite(bytes)) return '—'
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
  const index = Math.min(units.length - 1, Math.floor(Math.log(Math.max(1, Math.abs(bytes))) / Math.log(1024)))
  return `${formatCompactSignificant(bytes / 1024 ** index)} ${units[index]}`
}

export function ResourceFeedback({ resource, label }: {
  resource: { loading: boolean; error: string; retry: () => void }; label: string
}) {
  if (resource.error) return <p role="alert">{label}读取失败 · {resource.error}{' '}
    <button type="button" onClick={resource.retry}>重试</button>
  </p>
  return resource.loading ? <p role="status">正在读取{label}</p> : null
}

export function StorageTable({ label, children }: { label: string; children: ReactNode }) {
  return <CatalogViewport className="storage-rows" label={label}>
    <table aria-label={label}>{children}</table>
  </CatalogViewport>
}

export function StorageDialog({ title, children, onClose, busy = false }: {
  title: string; children: ReactNode; onClose: () => void; busy?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useId()
  useLayoutEffect(() => {
    const node = dialog.current
    node?.showModal()
    return () => { if (node?.open) node.close() }
  }, [])

  return <dialog ref={dialog} className="storage-dialog" aria-labelledby={heading}
    onCancel={event => { if (busy) event.preventDefault() }}
    onClose={event => { if (!event.currentTarget.open) onClose() }}>
    <header className="storage-heading">
      <h2 id={heading}>{title}</h2>
      <button type="button" disabled={busy} onClick={() => dialog.current?.close()}>关闭</button>
    </header>
    {children}
  </dialog>
}

