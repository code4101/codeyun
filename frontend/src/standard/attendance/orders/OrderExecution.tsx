import React, { useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import Handsontable from 'handsontable/base'
import { registerAttendanceOrderHandsontableModules } from '@/features/attendance/handsontableOrderSetup'
import { createOrderExecutionController, HOT_TABLE_HEADER_HEIGHT, type OrderExecutionState } from './orderExecutionController'
import {
  INPUT_TABLE_HEADERS, QUERY_TABLE_HEADERS, REFUND_TABLE_HEADERS,
  inputColumns, queryCells, queryColumns, refundCells, refundColumns,
} from './orderExecutionRows'
import 'handsontable/styles/handsontable.css'
import 'handsontable/styles/ht-theme-main.css'
import './orderExecution.css'

type Controller = ReturnType<typeof createOrderExecutionController>
type Snapshot = ReturnType<Controller['getSnapshot']>
type TableKind = Parameters<Controller['attachTable']>[0]

export default function OrderExecution({ state, signal, refreshHistory }: {
  state: OrderExecutionState
  signal: AbortSignal
  refreshHistory: () => void
}) {
  const latest = useRef({ state, refreshHistory })
  latest.current = { state, refreshHistory }
  const [controller, setController] = useState<Controller | null>(null)
  useLayoutEffect(() => {
    if (signal.aborted) return
    const session = createOrderExecutionController(latest.current.state, signal, () => latest.current.refreshHistory())
    const stop = () => { session.dispose(); setController(null) }
    signal.addEventListener('abort', stop, { once: true })
    setController(session)
    return () => {
      signal.removeEventListener('abort', stop)
      session.dispose()
    }
  }, [signal])
  useLayoutEffect(() => { controller?.update(state) }, [controller, state])

  return controller && <OrderExecutionView controller={controller} />
}

function OrderExecutionView({ controller }: { controller: Controller }) {
  const view = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  const root = useRef<HTMLDivElement>(null)
  const queryBusy = view.configLoading || view.querying
  useLayoutEffect(() => { if (root.current) controller.observe(root.current) }, [controller])
  useEffect(() => {
    if (!view.notice) return
    const notice = view.notice
    const deadline = window.setTimeout(() => controller.dismissNotice(notice), 3000)
    return () => window.clearTimeout(deadline)
  }, [controller, view.notice])

  return <div ref={root} className="orders-layout">
    <section className="panel-card">
      <div className="panel-header"><h2>查询输入</h2></div>
      <OrderGrid controller={controller} kind="input" layout={view.input} rowHeaderWidth={view.rowHeaderWidth} />
      <div className="section-action-row">
        <button type="button" className="order-execute-button"
          disabled={!view.hasOrderPageData || view.querying || view.refunding || view.confirmingRefund || view.confirmingClear}
          onClick={() => void controller.clearOrderPageData()}><OrderIcon name="Delete" size={14} />清空数据</button>
        <button type="button" className="order-execute-button order-execute-primary"
          disabled={queryBusy || view.refunding || view.confirmingRefund} aria-busy={queryBusy}
          onClick={() => void controller.queryOrders()}>
          {queryBusy ? <OrderIcon name="Loading" size={14} className="order-execute-spinner" /> : <OrderIcon name="Search" size={14} />}
          查询已返款
        </button>
      </div>
    </section>
    {view.hasQueryRows && <section className="panel-card">
      <div className="panel-header"><h2>查询结果</h2></div>
      <OrderGrid controller={controller} kind="query" layout={view.query} rowHeaderWidth={view.rowHeaderWidth} />
      <div className="section-action-row">
        <button type="button" className="order-execute-button order-execute-danger"
          disabled={view.querying || view.confirmingRefund || view.refunding} aria-busy={view.refunding}
          onClick={() => void controller.refundOrders()}>
          {view.refunding ? <OrderIcon name="Loading" size={14} className="order-execute-spinner" /> : <OrderIcon name="VideoPlay" size={14} />}
          执行退款
        </button>
      </div>
      {view.refundError && <div className="refund-error-alert" role="alert">
        <OrderIcon name="WarningFilled" size={16} /><span>{view.refundError}</span>
        <button type="button" aria-label="关闭退款错误" onClick={controller.clearRefundError}>×</button>
      </div>}
    </section>}
    {view.hasRefundRows && <section className="panel-card">
      <div className="panel-header"><h2>退款结果</h2></div>
      <OrderGrid controller={controller} kind="refund" layout={view.refund} rowHeaderWidth={view.rowHeaderWidth} />
    </section>}
    {view.notice && <div className="order-execute-notice" data-tone={view.notice.tone}
      role={view.notice.tone === 'error' ? 'alert' : 'status'}>{view.notice.text}</div>}
    {view.confirmation && <ExecutionConfirmation key={view.confirmation.title} confirmation={view.confirmation}
      settle={controller.settleConfirmation} />}
  </div>
}

function OrderGrid({ controller, kind, layout, rowHeaderWidth }: {
  controller: Controller
  kind: TableKind
  layout: Snapshot[TableKind]
  rowHeaderWidth: number
}) {
  const host = useRef<HTMLDivElement>(null)
  const grid = useRef<Handsontable | null>(null)
  const { height, colWidths, stretchH } = layout
  const settings = useRef({ height, colWidths, stretchH, rowHeaderWidth })
  settings.current = { height, colWidths, stretchH, rowHeaderWidth }

  useLayoutEffect(() => {
    if (!host.current) return
    registerAttendanceOrderHandsontableModules()
    const input = kind === 'input'
    const query = kind === 'query'
    const instance = new Handsontable.Core(host.current, {
      ...settings.current,
      ...(input ? controller.inputHooks : query ? controller.queryHooks : controller.refundHooks),
      data: controller.getRows(kind),
      columns: input ? inputColumns : query ? queryColumns : refundColumns,
      colHeaders: input ? INPUT_TABLE_HEADERS : query ? QUERY_TABLE_HEADERS : REFUND_TABLE_HEADERS,
      cells: input ? undefined : query ? queryCells : refundCells,
      language: 'zh-CN',
      columnHeaderHeight: HOT_TABLE_HEADER_HEIGHT,
      rowHeaders: true,
      manualColumnResize: true,
      autoColumnSize: false,
      manualRowResize: true,
      copyPaste: true,
      contextMenu: true,
      autoRowSize: kind === 'refund' ? undefined : false,
      minSpareRows: input ? 1 : 0,
      renderAllRows: kind !== 'refund',
      autoWrapRow: true,
      autoWrapCol: true,
      selectionMode: 'multiple',
      outsideClickDeselects: false,
      themeName: 'ht-theme-main',
      licenseKey: 'non-commercial-and-evaluation',
    })
    try { instance.init() } catch (error) { instance.destroy(); throw error }
    grid.current = instance
    controller.attachTable(kind, instance)
    return () => {
      controller.attachTable(kind, null)
      grid.current = null
      instance.destroy()
    }
  }, [controller, kind])

  useLayoutEffect(() => {
    const table = grid.current
    if (!table) return
    const previous = table.getSettings()
    if (previous.height !== height || previous.colWidths !== colWidths
      || previous.stretchH !== stretchH || previous.rowHeaderWidth !== rowHeaderWidth) {
      table.updateSettings({ height, colWidths, stretchH, rowHeaderWidth })
    }
  }, [height, colWidths, stretchH, rowHeaderWidth])

  return <div className="sheet-frame"><div ref={host} /></div>
}

function ExecutionConfirmation({ confirmation, settle }: {
  confirmation: NonNullable<Snapshot['confirmation']>
  settle: (result: boolean) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useId()
  const description = useId()
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => { element?.close() }
  }, [])
  return <dialog ref={dialog} className="order-execute-dialog" data-safety={Boolean(confirmation.safety)}
    aria-labelledby={title} aria-describedby={description}
    onCancel={event => { event.preventDefault(); if (!confirmation.safety) settle(false) }}
    onClick={event => {
      if (confirmation.safety || event.target !== event.currentTarget) return
      const bounds = event.currentTarget.getBoundingClientRect()
      if (event.clientX < bounds.left || event.clientX > bounds.right
        || event.clientY < bounds.top || event.clientY > bounds.bottom) settle(false)
    }}>
    <header>
      <h2 id={title}>{confirmation.title}</h2>
      {!confirmation.safety && <button type="button" className="order-execute-dialog-close"
        aria-label="关闭" onClick={() => settle(false)}>×</button>}
    </header>
    <div className="order-execute-dialog-message">
      <OrderIcon name="WarningFilled" size={22} /><p id={description}>{confirmation.message}</p>
    </div>
    <footer>
      <button type="button" className="order-execute-button order-execute-cancel" onClick={() => settle(false)}>取消</button>
      <button type="button" className="order-execute-button order-execute-confirm" onClick={() => settle(true)}>{confirmation.confirmButtonText}</button>
    </footer>
  </dialog>
}

// Match the previous Element Plus glyphs without using their Vue wrappers.
const orderIconPaths = {
  Delete: 'M160 256H96a32 32 0 0 1 0-64h256V95.936a32 32 0 0 1 32-32h256a32 32 0 0 1 32 32V192h256a32 32 0 1 1 0 64h-64v672a32 32 0 0 1-32 32H192a32 32 0 0 1-32-32zm448-64v-64H416v64zM224 896h576V256H224zm192-128a32 32 0 0 1-32-32V416a32 32 0 0 1 64 0v320a32 32 0 0 1-32 32m192 0a32 32 0 0 1-32-32V416a32 32 0 0 1 64 0v320a32 32 0 0 1-32 32',
  Search: 'm795.904 750.72 124.992 124.928a32 32 0 0 1-45.248 45.248L750.656 795.904a416 416 0 1 1 45.248-45.248zM480 832a352 352 0 1 0 0-704 352 352 0 0 0 0 704',
  VideoPlay: 'M512 64a448 448 0 1 1 0 896 448 448 0 0 1 0-896m0 832a384 384 0 0 0 0-768 384 384 0 0 0 0 768m-48-247.616L668.608 512 464 375.616zm10.624-342.656 249.472 166.336a48 48 0 0 1 0 79.872L474.624 718.272A48 48 0 0 1 400 678.336V345.6a48 48 0 0 1 74.624-39.936z',
  Loading: 'M512 64a32 32 0 0 1 32 32v192a32 32 0 0 1-64 0V96a32 32 0 0 1 32-32m0 640a32 32 0 0 1 32 32v192a32 32 0 1 1-64 0V736a32 32 0 0 1 32-32m448-192a32 32 0 0 1-32 32H736a32 32 0 1 1 0-64h192a32 32 0 0 1 32 32m-640 0a32 32 0 0 1-32 32H96a32 32 0 0 1 0-64h192a32 32 0 0 1 32 32M195.2 195.2a32 32 0 0 1 45.248 0L376.32 331.008a32 32 0 0 1-45.248 45.248L195.2 240.448a32 32 0 0 1 0-45.248m452.544 452.544a32 32 0 0 1 45.248 0L828.8 783.552a32 32 0 0 1-45.248 45.248L647.744 692.992a32 32 0 0 1 0-45.248M828.8 195.264a32 32 0 0 1 0 45.184L692.992 376.32a32 32 0 0 1-45.248-45.248l135.808-135.808a32 32 0 0 1 45.248 0m-452.544 452.48a32 32 0 0 1 0 45.248L240.448 828.8a32 32 0 0 1-45.248-45.248l135.808-135.808a32 32 0 0 1 45.248 0',
  WarningFilled: 'M512 64a448 448 0 1 1 0 896 448 448 0 0 1 0-896m0 192a58.43 58.43 0 0 0-58.24 63.744l23.36 256.384a35.072 35.072 0 0 0 69.76 0l23.296-256.384A58.43 58.43 0 0 0 512 256m0 512a51.2 51.2 0 1 0 0-102.4 51.2 51.2 0 0 0 0 102.4',
}

function OrderIcon({ name, size, className }: { name: keyof typeof orderIconPaths; size: number; className?: string }) {
  return <svg width={size} height={size} viewBox="0 0 1024 1024" aria-hidden="true" className={className}>
    <path fill="currentColor" d={orderIconPaths[name]} />
  </svg>
}
