import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { AnnotationToolbar } from './AnnotationToolbar'
import type { AnnotationControls, AnnotationMode, AnnotationWorkspaceHandle } from './annotationControls'
import './annotationRoute.css'

const deviceKey = 'fanxiu.gameWindow2.entryId'
const windowKey = 'fanxiu.gameWindow2.windowKey'

function preferredDevice(devices: Device[]) {
  const mf = devices.find(device => /codepc[_-]mf| mf/i.test(`${device.id} ${device.device_id || ''} ${device.name}`))
  if (mf) return mf.id
  let saved: string | null = null
  try { saved = localStorage.getItem(deviceKey) } catch { /* optional preference */ }
  return devices.find(device => device.id === saved)?.id ?? devices[0]?.id ?? ''
}

export default function AnnotationRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <AnnotationView key={generation} {...services} />
}

function AnnotationView({ account, route, navigation }: ReactRouteServices) {
  const [devices, setDevices] = useState<Device[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const lastMode = useRef<AnnotationMode>('off')
  const requested = Array.isArray(route.query.entry_id) ? route.query.entry_id[0] : route.query.entry_id
  const selected = devices ? (requested || preferredDevice(devices)) : ''
  const allowed = devices?.some(device => device.id === selected) ?? false

  useEffect(() => {
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) lifetime.abort() })
    setError('')
    void fetchDevices(lifetime.signal).then(read => {
      if (!lifetime.signal.aborted) setDevices(read)
    }).catch(reason => { if (!lifetime.signal.aborted) setError(errorMessage(reason)) })
    return () => { stop(); lifetime.abort() }
  }, [account, attempt])

  function choose(entryId: string) {
    if (!devices?.some(device => device.id === entryId)) return
    const next = compatibilityHref({ path: route.path, hash: route.hash,
      query: { ...route.query, entry_id: entryId, window: 'mumu' } })
    if (next !== route.fullPath) navigation.replace(next)
  }

  useEffect(() => {
    if (!allowed) return
    try {
      localStorage.setItem(deviceKey, selected)
      localStorage.setItem(windowKey, 'mumu')
    } catch { /* optional preference */ }
    if (requested !== selected || route.query.window !== 'mumu') choose(selected)
  }, [allowed, selected, route.fullPath])

  function openScheduler() {
    const query = { ...route.query }
    if (allowed) query.entry_id = selected
    else delete query.entry_id
    navigation.push(compatibilityHref({ path: '/fanxiu/kernel-scheduler', query, hash: '' }))
  }

  const toolbar = { devices: devices ?? [], entryId: allowed ? selected : '', choose, openScheduler }
  return <section className="annotation-route">
    {allowed && devices ? <Workspace key={selected} account={account} navigation={navigation} entryId={selected}
      path={route.fullPath} devices={devices} lastMode={lastMode} toolbar={toolbar} /> : <>
      <AnnotationToolbar {...toolbar} controls={null} />
      {error ? <p role="alert">{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
        : !devices ? <p role="status">正在读取设备…</p>
        : selected ? <p role="alert">当前账号无法访问指定设备。</p>
        : <p>当前没有可用设备。</p>}
    </>}
  </section>
}

function Workspace({ account, navigation, entryId, devices, path, lastMode, toolbar }: {
  account: AccountSession; navigation: RouteNavigation; entryId: string; devices: Device[]; path: string
  lastMode: React.MutableRefObject<AnnotationMode>
  toolbar: Omit<React.ComponentProps<typeof AnnotationToolbar>, 'controls'>
}) {
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<AnnotationWorkspaceHandle | null>(null)
  const latestPath = useRef(path)
  latestPath.current = path
  const [controls, setControls] = useState<AnnotationControls | null>(null)
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)

  useLayoutEffect(() => {
    const target = host.current
    if (!target) return
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const dispose = () => { lifetime.abort(); mounted.current?.unmount(); mounted.current = null }
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) dispose() })
    setControls(null)
    setError('')
    void import('./mountAnnotationWorkspace').then(async ({ mountAnnotationWorkspace }) => {
      lifetime.signal.throwIfAborted()
      const workspace = await mountAnnotationWorkspace(target, account, entryId, devices, lastMode.current,
        latestPath.current, lifetime.signal, snapshot => {
          if (lifetime.signal.aborted) return
          lastMode.current = snapshot.mode
          setControls(snapshot)
        })
      if (lifetime.signal.aborted) { workspace.unmount(); return }
      mounted.current = workspace
      workspace.setLocation(latestPath.current)
    }).catch(reason => { if (!lifetime.signal.aborted) setError(errorMessage(reason)) })
    return () => { stop(); dispose() }
  }, [account, entryId, devices, lastMode, attempt])

  useLayoutEffect(() => { mounted.current?.setLocation(path) }, [path])
  useLayoutEffect(() => navigation.beforeLeave?.(async () => await mounted.current?.flush() ?? true), [navigation])
  return <>
    <AnnotationToolbar {...toolbar} controls={controls} />
    {error ? <p role="alert">{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : !controls && <p role="status">正在加载标注工作区…</p>}
    <div ref={host} className="annotation-editor-host" />
  </>
}
