import React, { useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import type { PurchasePlan } from './discountPlans'

const PRIORITY_WIDTH = 78
const MIN_COLUMN_WIDTH = 30
const KEYBOARD_RESIZE_STEP = 10

interface PurchasePlanCardProps {
  id: string
  title: string
  plans: PurchasePlan[]
  actionWidth: number
}

interface ColumnDrag {
  pointerId: number
  startX: number
  startWidth: number
}

export function PurchasePlanCard({ id, title, plans, actionWidth }: PurchasePlanCardProps) {
  const [resizedWidths, setResizedWidths] = useState<Record<string, number>>({})
  const [availableWidth, setAvailableWidth] = useState(0)
  const tableScroll = useRef<HTMLDivElement>(null)
  const drag = useRef<ColumnDrag | null>(null)
  const columns = [
    { id: 'priority', label: '优先级', width: PRIORITY_WIDTH },
    { id: 'action', label: '建议顺序', width: actionWidth },
    { id: 'single-value', label: '单次', detail: '实付 / 面额', width: 118 },
    { id: 'single-rate', label: '单次折扣率', width: 110 },
    { id: 'uses', label: '次数', width: 72 },
    { id: 'total-value', label: '累计', detail: '实付 / 面额', width: 126 },
    { id: 'total-rate', label: '累计折扣率', width: 110 },
  ].map(column => ({
    ...column,
    fixedWidth: resizedWidths[column.id] ?? (column.id === 'priority' ? PRIORITY_WIDTH : undefined),
  }))
  const minWidth = columns.reduce((total, column) => total + (column.fixedWidth ?? column.width), 0)
  const flexibleWidth = columns.reduce((total, column) => total + (column.fixedWidth === undefined ? column.width : 0), 0)
  const extraWidth = Math.max(0, availableWidth - minWidth - 1)

  useLayoutEffect(() => {
    const scroll = tableScroll.current
    if (!scroll) return
    function measure() {
      if (scroll) setAvailableWidth(scroll.clientWidth)
    }
    const observer = new ResizeObserver(measure)
    measure()
    observer.observe(scroll)
    return () => observer.disconnect()
  }, [])

  function resizeColumn(columnId: string, width: number) {
    setResizedWidths(widths => ({ ...widths, [columnId]: Math.max(MIN_COLUMN_WIDTH, Math.round(width)) }))
  }

  function startResize(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0 || drag.current) return
    const cell = event.currentTarget.closest('th')
    if (!cell) return
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { pointerId: event.pointerId, startX: event.clientX, startWidth: cell.getBoundingClientRect().width }
  }

  function finishResize(event: PointerEvent<HTMLButtonElement>) {
    if (drag.current?.pointerId === event.pointerId) drag.current = null
  }

  return <section className="table-card">
    <h3 className="card-title" id={id}>{title}</h3>
    <div className="card-body">
      <div className="table-scroll" ref={tableScroll} role="region" aria-labelledby={id} tabIndex={0}>
        <table className="compact-table" aria-labelledby={id} style={{ minWidth }}>
          <colgroup>
            {columns.map(column => <col key={column.id} style={{
              width: column.fixedWidth ?? (column.width + extraWidth * column.width / flexibleWidth),
            }} />)}
          </colgroup>
          <thead>
            <tr>
              {columns.map(column => <th key={column.id} scope="col" aria-label={[column.label, column.detail].filter(Boolean).join(' ')}>
                <span className={column.detail ? 'stack-header' : undefined}>
                  {column.label}
                  {column.detail && <span>{column.detail}</span>}
                </span>
                <button
                  className="column-resize"
                  type="button"
                  aria-label={`调整${column.label}列宽`}
                  onPointerDown={startResize}
                  onPointerUp={finishResize}
                  onLostPointerCapture={finishResize}
                  onPointerMove={event => {
                    const activeDrag = drag.current
                    if (activeDrag?.pointerId === event.pointerId) {
                      resizeColumn(column.id, activeDrag.startWidth + event.clientX - activeDrag.startX)
                    }
                  }}
                  onKeyDown={event => {
                    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
                    const cell = event.currentTarget.closest('th')
                    if (!cell) return
                    event.preventDefault()
                    const step = event.key === 'ArrowRight' ? KEYBOARD_RESIZE_STEP : -KEYBOARD_RESIZE_STEP
                    resizeColumn(column.id, cell.getBoundingClientRect().width + step)
                  }}
                />
              </th>)}
            </tr>
          </thead>
          <tbody>
            {plans.map(plan => <tr key={plan.priority}>
              <td><span className="priority-badge">{plan.priority}</span></td>
              <td className="action-cell">{plan.actionLabel}</td>
              <td className="pair-cell"><strong>{plan.singleActualPayment}</strong>/ {plan.singleFaceValue}</td>
              <td><strong>{plan.singlePercentText}</strong></td>
              <td>{plan.limit} 次</td>
              <td className="pair-cell"><strong>{plan.cumulativeActualPayment}</strong>/ {plan.cumulativeFaceValue}</td>
              <td><strong>{plan.cumulativePercentText}</strong></td>
            </tr>)}
          </tbody>
        </table>
      </div>
    </div>
  </section>
}
