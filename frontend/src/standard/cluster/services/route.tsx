import React, { useSyncExternalStore } from 'react'
import { fetchDevices, type Device } from '@/api/deviceEntries'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { OcrService } from './OcrService'
import { ServiceTokens } from './ServiceTokens'
import './services.css'

export default function ClusterServices({ account, route, navigation }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token) return null
  return <ServicesWorkspace key={account.getGeneration()} route={route} navigation={navigation}
    isAdmin={Boolean(session.user?.is_superuser)} />
}

function deviceLocation(device: Device) {
  if (device.mode === 'local') return '本地'
  if (!device.server_url) return '远程'
  try {
    return new URL(device.server_url).host
  } catch {
    return device.server_url.replace(/^https?:\/\//, '')
  }
}

function ServicesWorkspace({ route, navigation, isAdmin }: Pick<ReactRouteServices, 'route' | 'navigation'> & { isAdmin: boolean }) {
  const devices = useCatalogResource(fetchDevices)
  const url = new URL(route.fullPath, window.location.origin)
  const selectedId = url.searchParams.get('entry_id')
  const device = devices.data?.find(item => item.id === selectedId) ?? devices.data?.[0]

  function selectDevice(id: string) {
    if (id === selectedId) return
    url.searchParams.set('entry_id', id)
    void navigation.replace(url.pathname + url.search + url.hash)
  }

  return <div className="services-page">
    <aside className="services-panel devices-panel">
      <header className="services-heading">
        <h1>服务管理</h1>
        <button type="button" disabled={devices.loading} onClick={devices.retry}>刷新设备</button>
      </header>
      {devices.loading && <p role="status">正在读取设备</p>}
      {devices.error && <p role="alert">{devices.error}</p>}
      {devices.data?.length === 0 && <p>暂无设备入口</p>}
      {!!devices.data?.length && <CatalogViewport label="设备列表">
        <div className="services-device-list">
          {devices.data.map(item => <button type="button" key={item.id} aria-pressed={device?.id === item.id}
            onClick={() => selectDevice(item.id)}>
            <span>{item.name}</span><small>{deviceLocation(item)}</small>
          </button>)}
        </div>
      </CatalogViewport>}
    </aside>
    {device && <main className="services-content" key={`${device.id}:${isAdmin}`}>
      <OcrService entryId={device.id} isAdmin={isAdmin} />
      {isAdmin ? <ServiceTokens entryId={device.id} /> : <section className="services-panel services-heading">
        <h2>Token</h2><span>管理员可管理</span>
      </section>}
    </main>}
  </div>
}
