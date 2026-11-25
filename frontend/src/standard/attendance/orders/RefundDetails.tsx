import React, { useEffect, useRef, useState, type FormEvent } from 'react'
import { fetchAttendanceOrderRefundDetails } from '@/api/attendance'
import { errorMessage } from '@/api/httpErrors'
import { EMPTY_DETAIL_DRAFT, formatMoney, normalizeOrderId, persistDetailDraft, restoreDetailDraft } from './orderDrafts'

interface Props {
  device: string | undefined
  loadingConfig: boolean
  draftKey: string | null
  signal: AbortSignal
}

export function RefundDetails({ device, loadingConfig, draftKey, signal }: Props) {
  const [draft, setDraft] = useState(() => restoreDetailDraft(draftKey))
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [loading, setLoading] = useState(false)
  const request = useRef<AbortController | null>(null)
  const confirmation = useRef<HTMLDialogElement>(null)

  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    if (!signal.aborted) persistDetailDraft(draftKey, draft)
  }, [draft, draftKey, signal])

  async function lookup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (request.current || loadingConfig || signal.aborted || confirmation.current?.open) return
    const orderId = normalizeOrderId(draft.orderId)
    setStatus('')
    if (!device || !orderId) {
      setError(device ? '请输入订单号' : '请先去考勤配置里设置全局执行设备')
      return
    }
    const pending = new AbortController()
    const requestSignal = AbortSignal.any([signal, pending.signal])
    request.current = pending
    setLoading(true)
    setError('')
    try {
      const result = await fetchAttendanceOrderRefundDetails({
        order_id: orderId,
        execution_device_entry_id: device,
      }, requestSignal)
      if (!requestSignal.aborted) {
        setDraft({ orderId, summary: result.summary, rows: result.rows, searched: true })
        setStatus(result.rows.length ? `已查询到 ${result.rows.length} 笔退款记录` : '未查到退款记录')
      }
    } catch (reason) {
      if (!requestSignal.aborted) setError(errorMessage(reason) || '退款详情查询失败')
    } finally {
      if (request.current === pending) request.current = null
      if (!requestSignal.aborted) setLoading(false)
    }
  }

  function clear() {
    if (signal.aborted) return
    request.current?.abort()
    request.current = null
    setLoading(false)
    setDraft(EMPTY_DETAIL_DRAFT)
    persistDetailDraft(draftKey, EMPTY_DETAIL_DRAFT)
    setError('')
    setStatus('详情查询数据已清空')
    confirmation.current?.close()
  }

  return <div className="order-views">
    <section className="order-panel">
      <h2>退款详情</h2>
      <form className="detail-search" onSubmit={lookup}>
        <label>订单号
          <input type="search" placeholder="支持微信支付单号、商户单号、退款单号" value={draft.orderId} disabled={loading}
            onChange={event => {
              setDraft(previous => ({ ...previous, orderId: event.target.value }))
              setStatus('')
              setError('')
            }} />
        </label>
        <div className="detail-actions">
          <button type="button" disabled={!draft.orderId.trim() && !draft.searched} onClick={() => confirmation.current?.showModal()}>清空数据</button>
          <button type="submit" className="order-primary" disabled={loading || loadingConfig}>{loading ? '查询中…' : '查询详情'}</button>
        </div>
      </form>
      {error && <p role="alert" className="order-error">{error}</p>}
      {status && <p role="status" className="order-status">{status}</p>}
    </section>
    {draft.summary && <section className="order-panel">
      <h2>查询摘要</h2>
      <dl className="order-metrics">
        <div><dt>退款笔数</dt><dd>{draft.summary.row_count}</dd></div>
        <div><dt>退款总额</dt><dd>{formatMoney(draft.summary.refund_amount_total)}</dd></div>
      </dl>
    </section>}
    {draft.searched && <section className="order-panel">
      <h2>退款明细</h2>
      <div className="order-table-scroll order-detail-table">
        <table className="order-table" aria-label="退款明细">
          <thead><tr>{['退款完成时间', '退款单号', '退款金额', '退款状态', '申请人'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
          <tbody>{draft.rows.map((row, index) => <tr key={`${row.refund_id}:${index}`}>
            <td>{row.completed_at || '-'}</td><td className="order-code">{row.refund_id || '-'}</td>
            <td>{formatMoney(row.refund_amount)}</td><td>{row.refund_status || '-'}</td><td>{row.applicant || '-'}</td>
          </tr>)}{!draft.rows.length && <tr><td className="order-empty" colSpan={5}>未查到退款记录</td></tr>}</tbody>
        </table>
      </div>
      <div className="order-mobile-records">
        {draft.rows.map((row, index) => <article className="order-mobile-card" key={`${row.refund_id}:${index}`}>
          <header><strong>{formatMoney(row.refund_amount)}</strong><strong>{row.refund_status || '-'}</strong></header>
          <span>{row.completed_at || '-'}</span>
          <dl><div><dt>退款单号</dt><dd>{row.refund_id || '-'}</dd></div>
            <div><dt>申请人</dt><dd>{row.applicant || '-'}</dd></div></dl>
        </article>)}
        {!draft.rows.length && <p className="order-empty">未查到退款记录</p>}
      </div>
    </section>}
    <dialog ref={confirmation} className="order-dialog" aria-labelledby="order-clear-title">
      <h2 id="order-clear-title">清空数据</h2>
      <p>清空当前详情查询输入和查询结果？</p>
      <div className="detail-actions"><button type="button" autoFocus onClick={() => confirmation.current?.close()}>取消</button>
        <button type="button" className="order-primary" onClick={clear}>清空</button></div>
    </dialog>
  </div>
}
