import React, { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import api from '@/api'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { RuntimeIcon } from './runtimeIcons'
import type { MountedRuntimeOperations, RuntimeOperationsBinding } from './runtimeOperationsContract'
import { loadRuntime, readRuntimeCache, readSelectedDevice, runtimeErrorStatus, storeRuntimeCache, storeSelectedDevice, type RuntimeReading } from './runtimeState'
import styles from './runtimeRoute.module.css'

const HardwareTemperatures = lazy(() => import('./HardwareTemperatures'))
const RuntimeMetrics = lazy(() => import('@/features/runtime/RuntimeSystemMetricsChart'))
const temperatureHash = '#hardware-temperature'

export default function RuntimeRoute(services: ReactRouteServices) {
  const generation = useSyncExternalStore(services.account.subscribe, services.account.getGeneration)
  return <RuntimePage key={generation} {...services} />
}

function RuntimePage({ account, navigation, route }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [devices, setDevices] = useState<Device[]>()
  const [deviceError, setDeviceError] = useState('')
  const openDeviceDialog = useRef<(() => void) | null>(null)
  const lifetime = useRef<AbortController | null>(null)
  const rosterRequest = useRef<AbortController | null>(null)
  const reorder = useRef(false)
  const dragging = useRef<string | null>(null)
  const currentRoute = useRef(route)
  currentRoute.current = route

  const entry = route.query.entry_id || route.query.device_id
  const requested = Array.isArray(entry) ? entry[0] : entry
  const stored = user && readSelectedDevice(user.id)
  const local = route.hash === temperatureHash ? devices?.find(device => device.mode === 'local') : undefined
  const device = local ?? devices?.find(item => item.id === (requested || stored) || item.device_id === (requested || stored)) ?? devices?.[0]

  const select = useCallback((entryId: string, replace = false) => {
    const current = currentRoute.current
    const query: ReactRouteServices['route']['query'] = { ...current.query, entry_id: entryId }
    delete query.device_id
    const target = compatibilityHref({ path: current.path, query, hash: current.hash === temperatureHash ? '' : current.hash })
    if (target !== current.fullPath) navigation[replace ? 'replace' : 'push'](target)
  }, [navigation])

  const refreshDevices = useCallback(async (preferred?: string) => {
    const scope = lifetime.current
    if (!scope || scope.signal.aborted) return
    rosterRequest.current?.abort()
    const request = new AbortController()
    rosterRequest.current = request
    const signal = AbortSignal.any([scope.signal, request.signal])
    setDeviceError('')
    try {
      const roster = await fetchDevices(signal)
      if (signal.aborted) return
      setDevices(roster)
      if (preferred && roster.some(item => item.id === preferred)) select(preferred, true)
    } catch (error) {
      if (signal.aborted) return
      const status = runtimeErrorStatus(error)
      if (status === 401 || status === 403) setDevices([])
      setDeviceError(errorMessage(error))
    }
  }, [select])

  useLayoutEffect(() => {
    const scope = new AbortController()
    const generation = account.getGeneration()
    lifetime.current = scope
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) scope.abort() })
    void refreshDevices()
    return () => { scope.abort(); unsubscribe() }
  }, [account, refreshDevices])

  useEffect(() => {
    if (user && device) storeSelectedDevice(user.id, device.id)
  }, [user?.id, device?.id])

  async function drop(target: string) {
    const source = dragging.current
    dragging.current = null
    const signal = lifetime.current?.signal
    if (!source || source === target || !devices || !signal || signal.aborted || reorder.current) return
    const next = [...devices]
    const from = next.findIndex(item => item.id === source)
    const to = next.findIndex(item => item.id === target)
    if (from < 0 || to < 0) return
    const [item] = next.splice(from, 1)
    next.splice(to, 0, item)
    reorder.current = true
    try {
      await api.post('/devices/reorder', next.map(item => item.id), { signal })
      if (!signal.aborted) await refreshDevices()
    } catch (error) {
      if (!signal.aborted) setDeviceError(errorMessage(error))
    } finally { reorder.current = false }
  }

  return <main className={styles.page}>
    <h1>运行管理</h1>
    <div className={styles.headerDivider} role="separator" />
    <div className={styles.content}>
    {devices && <div className={styles.deviceBar}>
    <div className={styles.devices} role="tablist" aria-label="设备">
      {devices?.map((entry, index) => <button key={entry.id} type="button" role="tab" aria-selected={device?.id === entry.id}
        className={styles.device} draggable={devices.length > 1} onClick={() => select(entry.id)} onDragStart={event => {
          dragging.current = entry.id
          event.dataTransfer.effectAllowed = 'move'
          event.dataTransfer.setData('text/plain', entry.id)
        }} onDragEnd={() => { dragging.current = null }} onDragOver={event => {
          if (dragging.current) event.preventDefault()
        }} onDrop={event => { event.preventDefault(); void drop(entry.id) }} onKeyDown={event => {
          const offset = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
          if (!offset) return
          event.preventDefault()
          const next = event.currentTarget.parentElement?.children[(index + offset + devices.length) % devices.length]
          if (next instanceof HTMLButtonElement) { next.focus(); next.click() }
        }}><strong>{entry.name || entry.device_id}</strong><small>{deviceLabel(entry)}</small></button>)}
      <button type="button" className={styles.addDevice} onClick={() => openDeviceDialog.current?.()}>
        <RuntimeIcon name="plus" /> 添加设备
      </button>
    </div>
    </div>}
    {deviceError ? <p role="alert">{deviceError} <button type="button" onClick={() => void refreshDevices()}>重试</button></p>
      : !devices ? <p role="status">正在读取设备…</p> : !devices.length && <p>当前没有关联设备</p>}
    {devices && <>
      <DeviceRuntime key={device?.id ?? 'empty'} device={device} devices={devices} account={account} accountId={user?.id}
        openDeviceDialog={openDeviceDialog} temperatureLink={route.hash === temperatureHash} refreshDevices={refreshDevices}
        selectDevice={select} navigate={navigation.push} />
    </>}
    </div>
  </main>
}

function deviceLabel(device: Device) {
  if (device.mode === 'local') return '本地入口'
  if (!device.server_url) return '远程入口'
  try { return `远程 · ${new URL(device.server_url).host}` }
  catch { return `远程 · ${device.server_url.replace(/^https?:\/\//, '')}` }
}

function DeviceRuntime({ device, devices, account, accountId, openDeviceDialog, temperatureLink, refreshDevices, selectDevice, navigate }: {
  device?: Device
  devices: Device[]
  account: ReactRouteServices['account']
  accountId?: number
  openDeviceDialog: React.MutableRefObject<(() => void) | null>
  temperatureLink: boolean
  refreshDevices: (preferred?: string) => Promise<void>
  selectDevice: (entryId: string) => void
  navigate: (target: string) => void
}) {
  const [reading, setReading] = useState<RuntimeReading>()
  const [statusError, setStatusError] = useState('')
  const [connectionError, setConnectionError] = useState(false)
  const monitor = useRef<HTMLElement>(null)
  const temperature = useRef<HTMLElement>(null)
  const [monitorVisible, setMonitorVisible] = useState(false)
  const safeCache = useRef(true)
  const cache = useMemo(() => accountId !== undefined && device ? readRuntimeCache(accountId, device) : undefined, [accountId, device])
  const current = reading ?? (safeCache.current ? cache : undefined)
  const runtime = current?.runtime
  const legacy = current?.legacy
  const read = useCallback(async (signal: AbortSignal) => {
    if (!device) return
    const generation = account.getGeneration()
    const request = new AbortController()
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) request.abort() })
    const scope = AbortSignal.any([signal, request.signal])
    try {
      const next = await loadRuntime(device, scope)
      if (scope.aborted) return
      setReading(next)
      setStatusError('')
      setConnectionError(false)
      safeCache.current = true
      if (accountId !== undefined) storeRuntimeCache(accountId, device.id, next)
    } catch (error) {
      if (scope.aborted) return
      const status = runtimeErrorStatus(error)
      if (status === 401 || status === 403) {
        safeCache.current = false
        if (accountId !== undefined) storeRuntimeCache(accountId, device.id)
        setReading(undefined)
      }
      setConnectionError(status === 401 || status === 502 || (error as { code?: string })?.code === 'ERR_NETWORK')
      setStatusError(status === 403 ? '没有读取当前设备运行状态的权限' : errorMessage(error))
    } finally { unsubscribe() }
  }, [device, account, accountId])
  const { loading, refresh } = useCatalogPolling(read, 3000)

  useEffect(() => {
    const element = monitor.current
    if (!element || monitorVisible) return
    if (!('IntersectionObserver' in window)) { setMonitorVisible(true); return }
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) { setMonitorVisible(true); observer.disconnect() }
    }, { rootMargin: '240px 0px' })
    observer.observe(element)
    return () => observer.disconnect()
  }, [monitorVisible, device])
  useEffect(() => {
    if (temperatureLink) temperature.current?.scrollIntoView({ block: 'start' })
  }, [temperatureLink, device?.mode])

  return <div className={styles.runtime} role="tabpanel" aria-label={device?.name || '运行状态'}>
    {statusError && <p role="alert">{statusError} <button type="button" onClick={() => void refresh()}>重试</button></p>}
    {legacy && <p role="status">当前设备通过旧任务接口提供服务列表</p>}
    <OperationsHost account={account} state={{ device, devices, runtime, connectionError, loading: loading && !runtime }}
      openDeviceDialog={openDeviceDialog} refreshStatus={refresh} refreshDevices={refreshDevices} selectDevice={selectDevice} navigate={navigate} />
    {device && <section ref={monitor} aria-label="资源监控" className={styles.monitor}>
      {monitorVisible ? <Suspense fallback={<p role="status">正在加载资源监控…</p>}>
        <RuntimeMetrics entryId={device.id} account={account} />
      </Suspense> : <>
        <h2 className={styles.monitorTitle}>资源监控</h2>
        <div className={styles.monitorPlaceholder}>滚动到此区域后加载</div>
      </>}
    </section>}
    {device?.mode === 'local' && <section ref={temperature} id="hardware-temperature" aria-label="设备温度" className={styles.monitor}>
      <Suspense fallback={<p role="status">正在加载设备温度…</p>}><HardwareTemperatures account={account} /></Suspense>
    </section>}
  </div>
}

function OperationsHost({ account, state, openDeviceDialog, refreshStatus, refreshDevices, selectDevice, navigate }:
  Omit<RuntimeOperationsBinding, 'signal'> & { account: ReactRouteServices['account']; openDeviceDialog: React.MutableRefObject<(() => void) | null> }) {
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<MountedRuntimeOperations | null>(null)
  const latest = useRef({ state, refreshStatus, refreshDevices, selectDevice, navigate })
  latest.current = { state, refreshStatus, refreshDevices, selectDevice, navigate }
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [attempt, retry] = useState(0)

  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const generation = account.getGeneration()
    const lifetime = new AbortController()
    const destroy = () => {
      lifetime.abort()
      mounted.current?.unmount()
      mounted.current = null
      openDeviceDialog.current = null
    }
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) destroy() })
    setReady(false)
    setError('')
    void import('./mountRuntimeOperations').then(module => {
      if (lifetime.signal.aborted) return
      mounted.current = module.mountRuntimeOperations(element, {
        state: latest.current.state,
        signal: lifetime.signal,
        refreshStatus: async () => { if (!lifetime.signal.aborted) await latest.current.refreshStatus() },
        refreshDevices: async preferred => { if (!lifetime.signal.aborted) await latest.current.refreshDevices(preferred) },
        selectDevice: entryId => { if (!lifetime.signal.aborted) latest.current.selectDevice(entryId) },
        navigate: target => { if (!lifetime.signal.aborted) latest.current.navigate(target) },
      })
      openDeviceDialog.current = mounted.current.openDeviceDialog
      setReady(true)
    }).catch(reason => { if (!lifetime.signal.aborted) setError(errorMessage(reason)) })
    return () => { unsubscribe(); destroy() }
  }, [account, attempt, openDeviceDialog])
  useLayoutEffect(() => { mounted.current?.update(state) }, [state])

  return <section aria-label="设备与任务操作">
    {error ? <p role="alert">{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : !ready && <p role="status">正在加载设备与任务操作…</p>}
    <div ref={host} />
  </section>
}
