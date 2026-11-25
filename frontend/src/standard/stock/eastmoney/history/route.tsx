import React, { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { fetchAllEastmoneyTradeRecords, fetchEastmoneyTradeRecords, type EastmoneyTradeRecord } from '@/api/eastmoney'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { SummaryTable, TradesTable } from './HistoryTables'
import { securityOptions, sortSummary, summarizeTrades, type SummarySort, type SummarySortKey } from './historyModel'
import { SecurityFilter } from './SecurityFilter'
import './history.css'

const sizes = [20, 50, 100, 200]
const none: EastmoneyTradeRecord[] = []

export default function EastmoneyHistory({ account }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return session.token ? <HistoryWorkspace key={account.getGeneration()} /> : null
}

function HistoryWorkspace() {
  const [view, setView] = useState<'detail' | 'summary'>('detail')
  const [filter, setFilter] = useState('')
  const [filterOpen, setFilterOpen] = useState(false)
  const [historyRequested, setHistoryRequested] = useState(false)
  const [sort, setSort] = useState<SummarySort>({ key: 'buyAmount', direction: 'descending' })
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(50)
  const [total, setTotal] = useState(0)
  const readDetail = useCallback((signal: AbortSignal) => fetchEastmoneyTradeRecords({
    security_code: filter || undefined, limit: size, offset: (page - 1) * size,
  }, signal), [filter, page, size])
  const details = useCatalogResource(readDetail)
  const history = useCatalogResource(historyRequested ? fetchAllEastmoneyTradeRecords : null)
  const options = useMemo(() => securityOptions(history.data ?? none), [history.data])
  const summary = useMemo(() => summarizeTrades(history.data ?? none), [history.data])
  const sorted = useMemo(() => sortSummary(summary, sort), [summary, sort])
  useEffect(() => {
    if (!details.data) return
    const latest = details.data.total
    setTotal(latest)
    setPage(current => Math.min(current, Math.max(1, Math.ceil(latest / size))))
  }, [details.data, size])

  function changeSort(key: SummarySortKey) {
    setSort(current => ({
      key,
      direction: current.key === key ? (current.direction === 'ascending' ? 'descending' : 'ascending')
        : (key === 'security' || key === 'market') ? 'ascending' : 'descending',
    }))
  }
  const active = view === 'detail' ? details : history
  return <main className="trade-history-page">
    <h1>历史数据</h1>
    <div className="trade-history-actions" role="group" aria-label="历史数据视图">
      <button type="button" aria-pressed={view === 'detail'} onClick={() => setView('detail')}>成交明细</button>
      <button type="button" aria-pressed={view === 'summary'} onClick={() => {
        setHistoryRequested(true)
        setView('summary')
      }}>证券汇总</button>
    </div>
    <section className="trade-history-panel">
      {active.loading && <p role="status">{view === 'summary' ? '正在汇总历史成交' : '正在读取成交明细'}</p>}
      {active.error && <p role="alert">{active.error}{' '}<button type="button" onClick={active.retry}>重试</button></p>}
      {view === 'detail' ? <>
        <TradesTable rows={details.data?.items ?? none} filter={filter} openFilter={() => {
          setHistoryRequested(true)
          setFilterOpen(true)
        }} />
        {details.data?.items.length === 0 && <p>暂无历史成交数据</p>}
        <footer className="trade-history-actions">
          <span>共 {total} 笔</span>
          <StandardPagination page={page} pageSize={size} total={total} pageSizeOptions={sizes} disabled={details.loading}
            onPageChange={setPage} onPageSizeChange={value => { setSize(value); setPage(1) }} />
        </footer>
      </> : <>
        <SummaryTable rows={sorted} sort={sort} changeSort={changeSort} />
        {history.data && !sorted.length && <p>暂无证券汇总数据</p>}
        <footer>共 {sorted.length} 个证券</footer>
      </>}
    </section>
    {filterOpen && <SecurityFilter options={options} selected={filter} loading={history.loading}
      error={history.error} retry={history.retry} close={() => setFilterOpen(false)}
      select={code => { setFilter(code); setPage(1); setFilterOpen(false) }} />}
  </main>
}
