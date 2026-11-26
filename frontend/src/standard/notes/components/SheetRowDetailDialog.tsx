import React, { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { WorkbookDialog } from '../sheets-manager/WorkbookControls'
import { WorkbookScroll } from '../sheets-manager/WorkbookDock'
import './sheetRowDetailDialog.css'

const sizeKey = 'codeyun.noteSheet.rowDetailDialog.size.v1'
type Size = { width: number; height: number }

export interface SheetRowDetailField {
  key: number | string
  marker: string
  label: string
  rawValue: string
  value: string
  editable: boolean
  valueStyle?: CSSProperties | null
  link?: { url: string } | null
  update: (value: string) => void
}

export interface SheetRowDetailDialogProps {
  title: string
  fields: readonly SheetRowDetailField[]
  close: () => void
  confirm?: () => void
}

function readSize(): Size | undefined {
  try {
    const value = JSON.parse(localStorage.getItem(sizeKey) ?? 'null') as Partial<Size> | null
    if (typeof value?.width === 'number' && typeof value.height === 'number'
      && Number.isFinite(value.width) && Number.isFinite(value.height) && value.width > 0 && value.height > 0) {
      return { width: value.width, height: value.height }
    }
  } catch {
    // Resizing still works with browser storage unavailable.
  }
}

function observeSize(dialog: HTMLDialogElement) {
  let previous: Size | undefined
  let saveTimer: number | undefined
  function save() {
    try { localStorage.setItem(sizeKey, JSON.stringify(previous)) } catch { /* preference is optional */ }
  }
  const observer = new ResizeObserver(() => {
    const size = { width: dialog.offsetWidth, height: dialog.offsetHeight }
    if (!size.width || !size.height) return
    if (previous && (size.width !== previous.width || size.height !== previous.height)) {
      window.clearTimeout(saveTimer)
      saveTimer = window.setTimeout(() => { save(); saveTimer = undefined }, 250)
    }
    previous = size
  })
  observer.observe(dialog)
  return () => {
    observer.disconnect()
    if (saveTimer !== undefined) {
      window.clearTimeout(saveTimer)
      save()
    }
  }
}

function RowField({ field }: { field: SheetRowDetailField }) {
  const [draft, setDraft] = useState(field.rawValue)
  useLayoutEffect(() => { setDraft(field.rawValue) }, [field.rawValue])
  return <div className={`sheet-row-detail-item${field.value ? '' : ' is-empty'}`}>
    <div className="sheet-row-detail-key">
      <span className="sheet-row-detail-marker">{field.marker}</span>
      <span>{field.label}</span>
    </div>
    <div className="sheet-row-detail-value" style={field.valueStyle ?? undefined}>
      {field.editable ? <textarea className="sheet-row-detail-editor" aria-label={field.label}
        rows={Math.min(6, draft.split('\n').length)} value={draft} onKeyDown={event => event.stopPropagation()}
        onChange={event => {
          const value = event.currentTarget.value
          setDraft(value)
          field.update(value)
        }} />
        : field.link
          ? <a href={field.link.url} target="_blank" rel="noreferrer">{field.value || field.link.url}</a>
          : <span>{field.value || '--'}</span>}
    </div>
  </div>
}

export function SheetRowDetailDialog({ title, fields, close, confirm }: SheetRowDetailDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [size] = useState(readSize)
  const position = useRef({ x: 0, y: 0 })
  const drag = useRef<{ x: number; y: number; bounds: DOMRect; startX: number; startY: number } | null>(null)
  useEffect(() => {
    if (dialog.current && typeof ResizeObserver !== 'undefined') return observeSize(dialog.current)
  }, [])

  function startDrag(event: PointerEvent<HTMLHeadingElement>) {
    const element = dialog.current
    if (!element || event.button !== 0) return
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = {
      x: event.clientX, y: event.clientY, bounds: element.getBoundingClientRect(),
      startX: position.current.x, startY: position.current.y,
    }
  }

  function move(event: PointerEvent<HTMLHeadingElement>) {
    const start = drag.current
    const element = dialog.current
    if (!start || !element) return
    const dx = Math.max(-start.bounds.left, Math.min(innerWidth - start.bounds.right, event.clientX - start.x))
    const dy = Math.max(-start.bounds.top, Math.min(innerHeight - start.bounds.bottom, event.clientY - start.y))
    position.current = { x: start.startX + dx, y: start.startY + dy }
    element.style.translate = `${position.current.x}px ${position.current.y}px`
  }

  return <WorkbookDialog title={title} close={close} busy={false} dialogRef={dialog} style={size}
    className="sheet-row-detail-dialog" dismissOnBackdrop onSubmit={event => event.preventDefault()}
    header={<header className="sheet-row-detail-heading">
      <h2 onPointerDown={startDrag} onPointerMove={move} onLostPointerCapture={() => { drag.current = null }}>{title}</h2>
      <button type="button" aria-label="关闭" autoFocus onClick={close}>×</button>
    </header>}>
    <WorkbookScroll className="sheet-row-detail-list">
      {fields.map(field => <RowField key={field.key} field={field} />)}
    </WorkbookScroll>
    {confirm && <footer>
      <button type="button" onClick={close}>取消</button>
      <button type="button" onClick={confirm}>确认新增</button>
    </footer>}
  </WorkbookDialog>
}
