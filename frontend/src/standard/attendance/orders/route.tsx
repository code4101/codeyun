import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { fetchAttendanceConfig, type AttendanceConfigResponse } from '@/api/attendance'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf'
import type { mountOrderExecution, OrderExecutionState } from './mountOrderExecution'
import { detailDraftKey } from './orderDrafts'
import { RefundDetails } from './RefundDetails'
import { RefundHistory, type HistoryQuery } from './RefundHistory'
import './orders.css'

type OrderTab = 'refund' | 'detail'
type MountedExecution = ReturnType<typeof mountOrderExecution>

const tabs = [{ id: 'refund', label: '退款' }, { id: 'detail', label: '详情' }] as const
markBootPerf('attendance-orders.module')

export default function AttendanceOrdersRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <Orders key={generation} services={services} generation={generation} />
}

function Orders({ services, generation }: { services: ReactRouteServices; generation: number }) {
  const { account, route, navigation } = services
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const tab: OrderTab = route.query.tab === 'detail' ? 'detail' : 'refund'
  const [visitedRefund, setVisitedRefund] = useState(tab === 'refund')
  const [historyQuery, setHistoryQuery] = useState<HistoryQuery>({ page: 1, pageSize: 20, revision: 0 })
  const [lifetime] = useState(() => new AbortController())
  const [config, setConfig] = useState<AttendanceConfigResponse | null>(null)
  const [loadingConfig, setLoadingConfig] = useState(true)
  const [configError, setConfigError] = useState('')
  const [configAttempt, setConfigAttempt] = useState(0)
  const signal = lifetime.signal

  useLayoutEffect(() => {
    const stop = account.subscribe(() => { if (account.getGeneration() !== generation) lifetime.abort() })
    return () => { stop(); lifetime.abort() }
  }, [account, generation, lifetime])

  useEffect(() => {
    if (tab === 'refund') setVisitedRefund(true)
  }, [tab])

  useEffect(() => {
    const request = new AbortController()
    const requestSignal = AbortSignal.any([signal, request.signal])
    setLoadingConfig(true)
    setConfigError('')
    void markBootPerfAsync('attendance-orders.fetch-config', () => fetchAttendanceConfig(requestSignal)).then(result => {
      if (!requestSignal.aborted) setConfig(result)
    }, reason => {
      if (!requestSignal.aborted) setConfigError(errorMessage(reason) || '加载订单配置失败')
    }).finally(() => { if (!requestSignal.aborted) setLoadingConfig(false) })
    return () => request.abort()
  }, [configAttempt, signal])

  function select(next: OrderTab) {
    if (next === tab) return
    const location = new URL(route.fullPath, window.location.origin)
    if (next === 'detail') location.searchParams.set('tab', 'detail')
    else location.searchParams.delete('tab')
    navigation.replace(location.pathname + location.search + location.hash)
  }

  const draftKey = detailDraftKey(user)
  return <main className="attendance-orders">
    <div className="order-tabs" role="tablist" aria-label="订单页子页切换">
      {tabs.map(({ id, label }) => <button key={id} id={`attendance-orders-${id}-tab`} type="button" role="tab"
        aria-selected={tab === id} aria-controls={`attendance-orders-${id}`} onClick={() => select(id)}>{label}</button>)}
    </div>
    {configError && <p role="alert" className="order-error">{configError} <button type="button" onClick={() => setConfigAttempt(value => value + 1)}>重试</button></p>}
    {(visitedRefund || tab === 'refund') && <div id="attendance-orders-refund" className="order-views" role="tabpanel"
      aria-labelledby="attendance-orders-refund-tab" hidden={tab !== 'refund'}>
      <ExecutionHost state={{ config, configLoading: loadingConfig, userId: user?.id, username: user?.username, active: tab === 'refund' }}
        signal={signal} refreshHistory={() => setHistoryQuery(value => ({ ...value, page: 1, revision: value.revision + 1 }))} />
      <RefundHistory active={tab === 'refund'} query={historyQuery} changeQuery={setHistoryQuery} signal={signal} />
    </div>}
    {tab === 'detail' && <div id="attendance-orders-detail" role="tabpanel" aria-labelledby="attendance-orders-detail-tab">
      <RefundDetails key={draftKey} draftKey={draftKey} device={config?.current_execution_device?.entry_id}
        loadingConfig={loadingConfig} signal={signal} />
    </div>}
  </main>
}

function ExecutionHost({ state, signal, refreshHistory }: {
  state: OrderExecutionState
  signal: AbortSignal
  refreshHistory: () => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<MountedExecution | null>(null)
  const latest = useRef(state)
  const reload = useRef(refreshHistory)
  latest.current = state
  reload.current = refreshHistory
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useLayoutEffect(() => {
    let disposed = false
    const element = host.current
    if (!element) return
    function unmount() {
      disposed = true
      mounted.current?.unmount()
      mounted.current = null
    }
    signal.addEventListener('abort', unmount, { once: true })
    void import('./mountOrderExecution').then(module => {
      if (disposed || signal.aborted) return
      mounted.current = module.mountOrderExecution(element, latest.current, signal, () => reload.current())
      setReady(true)
    }).catch(reason => { if (!disposed && !signal.aborted) setError(errorMessage(reason)) })
    return () => { signal.removeEventListener('abort', unmount); unmount() }
  }, [attempt, signal])

  useLayoutEffect(() => { mounted.current?.update(state) }, [state])

  return <div className="order-execution-host">
    <div ref={host} />
    {error ? <p role="alert" className="order-error">加载订单操作失败：{error} <button type="button" onClick={() => {
      setError('')
      setAttempt(value => value + 1)
    }}>重试</button></p> : !ready && <p role="status" className="order-status">正在加载订单操作…</p>}
  </div>
}
