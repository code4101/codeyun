import React, { useCallback, useEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { getHardwareTemperatures, requestFullHardwareTemperatures, type TemperatureDevice, type TemperatureSnapshot } from '@/api/hardwareTemperatures'
import { errorMessage } from '@/api/httpErrors'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'
import type { AccountSession } from '@/features/account/accountSession'
import styles from './hardwareTemperatures.module.css'

const deviceLabels = { cpu: 'CPU', gpu: 'GPU', storage: '硬盘', motherboard: '主板', other: '设备' }
const statusLabels = { ok: '实时', partial: '部分可用', stale: '已中断', error: '不可用', unavailable: '不可用' }
const temperatureLabels = { normal: '正常', warm: '偏热', hot: '高温', unavailable: '未读取' }
type ElevationRequest = { controller: AbortController; timer?: number }

function formatTemperature(value: number) {
  return `${value.toFixed(Number.isInteger(value) ? 0 : 1)}°C`
}

function temperatureLevel(device: TemperatureDevice) {
  if (device.temperature == null) return 'unavailable'
  const storage = device.kind === 'storage'
  if (device.temperature >= (storage ? 70 : 90)) return 'hot'
  if (device.temperature >= (storage ? 65 : 80)) return 'warm'
  return 'normal'
}

function TemperatureRow({ device }: { device: TemperatureDevice }) {
  const level = temperatureLevel(device)
  return <article className={styles['device-row']}>
    <div className={styles['device-main']}>
      <span className={styles['device-kind']}>{deviceLabels[device.kind]}</span>
      <strong>{device.name}</strong>
      {device.drive_letters.length > 0 && <span className={styles['drive-letters']}>{device.drive_letters.join(' / ')}</span>}
    </div>
    {device.sensors.length > 0 ? <div className={styles['sensor-list']}>
      {device.sensors.map(sensor => <span key={sensor.id} className={styles['sensor-value']}>
        <span>{sensor.name}</span><strong>{formatTemperature(sensor.value)}</strong>
      </span>)}
    </div> : <div className={styles['sensor-unavailable']}>暂未读取到温度</div>}
    <div className={styles['device-temperature']} data-level={level}>
      <strong>{device.temperature == null ? '—' : formatTemperature(device.temperature)}</strong>
      <span>{temperatureLabels[level]}</span>
    </div>
  </article>
}

export default function HardwareTemperatures({ account }: { account: AccountSession }) {
  const [snapshot, setSnapshot] = useState<TemperatureSnapshot>()
  const [readError, setReadError] = useState('')
  const [elevating, setElevating] = useState(false)
  const [elevationNotice, setElevationNotice] = useState<{ message: string; error?: boolean }>()
  const elevation = useRef<ElevationRequest | null>(null)
  const cancelElevation = useCallback(() => {
    elevation.current?.controller.abort()
    window.clearTimeout(elevation.current?.timer)
    elevation.current = null
  }, [])
  useEffect(() => {
    const generation = account.getGeneration()
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) cancelElevation() })
    return () => { unsubscribe(); cancelElevation() }
  }, [account, cancelElevation])

  const read = useCallback(async (signal: AbortSignal) => {
    const generation = account.getGeneration()
    const request = new AbortController()
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) request.abort() })
    signal = AbortSignal.any([signal, request.signal])
    try {
      const next = await getHardwareTemperatures(signal)
      if (signal.aborted) return
      setSnapshot(next)
      setReadError('')
      if (next.elevated) setElevationNotice(undefined)
    } catch (error) {
      if (signal.aborted) return
      if (isAxiosError(error) && [401, 403].includes(error.response?.status ?? 0)) {
        cancelElevation()
        setElevating(false)
        setSnapshot(undefined)
        setReadError('没有读取本机温度的权限')
        setElevationNotice(undefined)
        return
      }
      setReadError('温度接口暂时无法连接')
      setSnapshot(previous => previous && { ...previous, status: 'stale', message: '温度接口暂时无法连接，保留最后一次读数' })
    } finally { unsubscribe() }
  }, [account, cancelElevation])
  const { loading, refresh } = useCatalogPolling(read, 2000)

  async function enableFullCollection() {
    if (elevation.current) return
    const request: ElevationRequest = { controller: new AbortController() }
    elevation.current = request
    setElevationNotice(undefined)
    setElevating(true)
    try {
      const { message } = await requestFullHardwareTemperatures(request.controller.signal)
      if (!request.controller.signal.aborted) setElevationNotice({ message })
    } catch (error) {
      if (!request.controller.signal.aborted) setElevationNotice({ message: errorMessage(error), error: true })
    } finally {
      if (!request.controller.signal.aborted) {
        request.timer = window.setTimeout(() => {
          elevation.current = null
          setElevating(false)
          void refresh()
        }, 1200)
      }
    }
  }

  const status = snapshot?.status ?? 'unavailable'
  const observedAt = snapshot?.observed_at ? new Date(snapshot.observed_at) : null
  const devices = snapshot?.devices ?? []
  return <div className={styles['temperature-section']}>
    <header className={styles['page-header']}>
      <div><h2>设备温度</h2><p>CodeYun 本机采集 · CPU、GPU 与硬盘当前温度</p></div>
      <div className={styles['live-state']} data-status={status}>
        <span className={styles['state-dot']} aria-hidden="true" />
        <span>{statusLabels[status]}</span>
        {observedAt && Number.isFinite(observedAt.getTime()) && <time dateTime={observedAt.toISOString()}>
          {observedAt.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
        </time>}
        {status === 'partial' && !snapshot?.elevated && <button type="button" className={styles['elevation-action']}
          disabled={elevating} onClick={() => void enableFullCollection()}>
          {elevating ? '正在请求完整温度…' : '读取完整温度'}
        </button>}
      </div>
    </header>
    <section className={styles['temperature-table']} aria-label="温度读数" aria-live="polite">
      <div className={styles['table-header']}><span>设备</span><span>传感器</span><span>当前</span></div>
      {devices.map(device => <TemperatureRow key={device.id} device={device} />)}
      {!devices.length && <div className={styles['empty-state']}>
        {snapshot?.message || readError || (loading ? '正在读取本机温度…' : '暂时没有可用的温度数据')}
      </div>}
    </section>
    {devices.length > 0 && status !== 'ok' && snapshot?.message && <p className={styles['status-note']} data-status={status}>
      {snapshot.message}
    </p>}
    {elevationNotice && <p className={styles['status-note']} role={elevationNotice.error ? 'alert' : 'status'}>
      {elevationNotice.message}
    </p>}
  </div>
}

