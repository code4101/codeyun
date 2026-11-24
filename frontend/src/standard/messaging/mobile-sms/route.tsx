import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { StandardPagination } from '@/components/StandardPagination'
import {
  fetchMobileSmsMessages, fetchMobileSmsStats,
  type MobileSmsListParams, type MobileSmsListResponse, type MobileSmsMessage, type MobileSmsStatsResponse,
} from '@/api/mobileSms'
import type { ReactRouteServices } from '@/router/reactRoute'
import './mobileSms.css'

type Query = Required<MobileSmsListParams>
type Filters = Pick<Query, 'address' | 'keyword' | 'device_id'>
type ListResult = { query: Query; data: MobileSmsListResponse } | { query: Query; error: string }
const initialFilters: Filters = { address: '', keyword: '', device_id: '' }

export default function MobileSmsPage({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <SmsWorkspace key={account.getGeneration()} />
}

function formatSmsTime(value: number | null | undefined) {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString()
}

function simText(row: MobileSmsMessage) {
  const parts = [
    typeof row.sim_slot_index === 'number' ? `卡${row.sim_slot_index + 1}` : '',
    row.sim_display_name || row.sim_carrier_name || '',
    typeof row.subscription_id === 'number' ? `sub ${row.subscription_id}` : '',
  ].filter(Boolean)
  return parts.join(' · ') || '—'
}

function errorText(error: unknown) {
  const candidate = error as { response?: { data?: { detail?: unknown } }; message?: string } | null
  const detail = candidate?.response?.data?.detail
  return typeof detail === 'string' ? detail : candidate?.message || '读取失败'
}

function SmsWorkspace() {
  const [draft, setDraft] = useState<Filters>(initialFilters)
  const [query, setQuery] = useState<Query>({ ...initialFilters, page: 1, page_size: 50 })
  const [result, setResult] = useState<ListResult | null>(null)
  const [stats, setStats] = useState<MobileSmsStatsResponse | null>(null)
  const [statsError, setStatsError] = useState('')
  const [refreshStats, setRefreshStats] = useState(0)
  const current = result?.query === query ? result : null
  const data = current && 'data' in current ? current.data : null
  const listError = current && 'error' in current ? current.error : ''

  useEffect(() => {
    const request = new AbortController()
    void fetchMobileSmsMessages(query, request.signal).then(data => {
      if (!request.signal.aborted) setResult({ query, data })
    }, error => {
      if (!request.signal.aborted) setResult({ query, error: errorText(error) })
    })
    return () => request.abort()
  }, [query])

  useEffect(() => {
    const request = new AbortController()
    void fetchMobileSmsStats(request.signal).then(data => {
      if (!request.signal.aborted) setStats(data)
    }, error => {
      if (!request.signal.aborted) setStatsError(errorText(error))
    })
    return () => request.abort()
  }, [refreshStats])

  function applyFilters(filters: Filters) {
    setDraft(filters)
    setQuery(previous => ({ ...previous, ...filters, address: filters.address.trim(), keyword: filters.keyword.trim(), page: 1 }))
    setStatsError('')
    setRefreshStats(previous => previous + 1)
  }

  function updateText(field: 'address' | 'keyword', value: string) {
    const next = { ...draft, [field]: value }
    if (!value && draft[field]) applyFilters(next)
    else setDraft(next)
  }

  const lastQuery = result?.query
  const sameFilters = lastQuery?.address === query.address && lastQuery?.keyword === query.keyword
    && lastQuery?.device_id === query.device_id
  const total = result && 'data' in result && sameFilters ? result.data.total : undefined
  const latest = stats?.latest
  const latestText = latest?.date_ms ? `${formatSmsTime(latest.date_ms)} · ${latest.address || '未知号码'}` : '暂无短信'

  return <div className="mobile-sms-page">
    <header className="page-header">
      <div className="title-block">
        <h1>短信数据</h1>
        {stats ? <span>{stats.total.toLocaleString()} 条 · 最新 {latestText}</span>
          : !statsError && <span role="status">正在加载统计…</span>}
      </div>
      <form className="filters" onSubmit={event => { event.preventDefault(); applyFilters(draft) }}>
        <select className="device-select" aria-label="设备" value={draft.device_id}
          onChange={event => applyFilters({ ...draft, device_id: event.target.value })}>
          <option value="">全部设备</option>
          {stats?.devices.map(device => <option key={device.device_id} value={device.device_id}>
            {device.device_id} · {device.count.toLocaleString()}
          </option>)}
        </select>
        <input type="search" className="address-input" aria-label="号码" placeholder="号码" value={draft.address}
          onChange={event => updateText('address', event.target.value)} />
        <input type="search" className="keyword-input" aria-label="搜索短信" placeholder="搜索短信" value={draft.keyword}
          onChange={event => updateText('keyword', event.target.value)} />
        <button type="submit">查询</button>
      </form>
    </header>

    <section className="message-list" aria-label="短信列表" aria-busy={!current} tabIndex={0}>
      {statsError && <p className="load-error" role="alert">统计加载失败。{statsError}</p>}
      {!current ? <p className="empty-state" role="status">正在加载短信…</p>
        : listError ? <p className="load-error" role="alert">短信加载失败。{listError}</p>
          : data?.items.length ? <table className="sms-table">
            <thead><tr><th scope="col">时间</th><th scope="col">号码</th><th scope="col">SIM</th><th scope="col">内容</th></tr></thead>
            <tbody>{data.items.map(row => <tr key={row.id}>
              <td className="time-cell">{formatSmsTime(row.date_ms)}</td>
              <td className="address-cell">{row.address || '—'}</td>
              <td className="sim-cell">{simText(row)}</td>
              <td className="body-cell">{row.body}</td>
            </tr>)}</tbody>
          </table> : <p className="empty-state">暂无短信</p>}
    </section>

    <footer className="page-footer">
      <span>第 {query.page} 页{total !== undefined && ` · ${total.toLocaleString()} 条`}</span>
      <StandardPagination page={query.page} pageSize={query.page_size} total={total ?? 0} disabled={!data}
        onPageChange={page => setQuery(previous => ({ ...previous, page }))}
        onPageSizeChange={pageSize => setQuery(previous => ({ ...previous, page: 1, page_size: pageSize }))} />
    </footer>
  </div>
}
