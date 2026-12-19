import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { getHardwareTemperatures, requestFullHardwareTemperatures, type TemperatureDevice, type TemperatureSensor, type TemperatureSnapshot } from '@/api/hardwareTemperatures'
import { errorMessage } from '@/api/httpErrors'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'
import type { AccountSession } from '@/features/account/accountSession'
import styles from './hardwareTemperatures.module.css'

const deviceLabels: Record<TemperatureDevice['kind'], string> = { cpu: 'CPU', gpu: 'GPU', storage: '硬盘', motherboard: '主板', other: '设备' }
const statusLabels = { ok: '实时', partial: '部分可用', stale: '已中断', error: '不可用', unavailable: '不可用' }
const temperatureLabels = { normal: '正常', warm: '偏热', hot: '高温', unavailable: '未读取' } as const
type TemperatureLevel = keyof typeof temperatureLabels
type ElevationRequest = { controller: AbortController; timer?: number }

const LANE_HEIGHT = 22
const LABEL_GAP = 8
const MAX_INLINE_LANES = 4

function formatTemperature(value: number) {
  return `${value.toFixed(Number.isInteger(value) ? 0 : 1)}°C`
}

function formatAxisValue(value: number) {
  return `${value.toFixed(Number.isInteger(value) ? 0 : 1)}°`
}

function validSensorValue(value: number) {
  return Number.isFinite(value) && value > 0 && value <= 150
}

function thresholdsFor(kind: TemperatureDevice['kind']) {
  return kind === 'storage' ? { warm: 65, hot: 70 } : { warm: 80, hot: 90 }
}

function temperatureLevel(kind: TemperatureDevice['kind'], value: number | null): TemperatureLevel {
  if (value == null) return 'unavailable'
  const thresholds = thresholdsFor(kind)
  if (value >= thresholds.hot) return 'hot'
  if (value >= thresholds.warm) return 'warm'
  return 'normal'
}

interface AxisScale {
  ticks: number[]
  percent: (value: number) => number
  warmPercent: number
  hotPercent: number
}

function buildAxisScale(kind: TemperatureDevice['kind'], values: number[]): AxisScale {
  const base = kind === 'storage' ? { min: 20, max: 80 } : { min: 20, max: 100 }
  let min = base.min
  let max = base.max
  if (values.length > 0) {
    const lowest = Math.min(...values)
    const highest = Math.max(...values)
    if (lowest < min) min = Math.floor((lowest - 5) / 10) * 10
    if (highest > max) max = Math.ceil((highest + 5) / 10) * 10
  }
  const span = Math.max(10, max - min)
  const step = span <= 60 ? 10 : 20
  const ticks: number[] = []
  for (let tick = Math.ceil(min / step) * step; tick <= max; tick += step) ticks.push(tick)
  const percent = (value: number) => Math.min(100, Math.max(0, ((value - min) / span) * 100))
  const thresholds = thresholdsFor(kind)
  return {
    ticks,
    percent,
    warmPercent: percent(thresholds.warm),
    hotPercent: percent(thresholds.hot),
  }
}

interface LabelEntry {
  id: string
  name: string
  value: number
  composite: boolean
  level: TemperatureLevel
}

interface LabelPlacement extends LabelEntry {
  leftPx: number
  lane: number
  width: number
}

function estimateTextWidth(text: string, fontSize: number) {
  let width = 0
  for (const char of text) width += /[⺀-鿿豈-﫿]/.test(char) ? fontSize * 1.05 : fontSize * 0.62
  return width
}

function estimateLabelWidth(entry: LabelEntry) {
  const value = formatAxisValue(entry.value)
  return Math.ceil(estimateTextWidth(entry.name, entry.composite ? 11.5 : 11) + estimateTextWidth(value, 12) + 14)
}

function layoutLabels(entries: LabelEntry[], scale: AxisScale, width: number): LabelPlacement[] | null {
  const ordered = [...entries].sort((a, b) => Number(b.composite) - Number(a.composite) || a.value - b.value)
  const placed: LabelPlacement[] = []
  for (const entry of ordered) {
    const labelWidth = estimateLabelWidth(entry)
    const rawCenter = (scale.percent(entry.value) / 100) * width
    const center = width <= labelWidth
      ? width / 2
      : Math.min(width - labelWidth / 2, Math.max(labelWidth / 2, rawCenter))
    let lane = 0
    while (lane < MAX_INLINE_LANES) {
      const conflicts = placed.some(item => item.lane === lane
        && Math.abs(item.leftPx - center) < (item.width + labelWidth) / 2 + LABEL_GAP)
      if (!conflicts) break
      lane += 1
    }
    if (lane >= MAX_INLINE_LANES) return null
    placed.push({ ...entry, leftPx: center, lane, width: labelWidth })
  }
  return placed
}

function useElementWidth() {
  const element = useRef<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const node = element.current
    if (!node) return
    const measure = () => {
      const next = Math.round(node.getBoundingClientRect().width)
      setWidth(previous => previous === next ? previous : next)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', measure)
      return () => window.removeEventListener('resize', measure)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  return [element, width] as const
}

function describeAxis(device: TemperatureDevice, overall: number | null, sensors: TemperatureSensor[]) {
  const parts: string[] = []
  if (overall != null) parts.push(`综合温度 ${formatTemperature(overall)}`)
  for (const sensor of sensors) parts.push(`${sensor.name} ${formatTemperature(sensor.value)}`)
  return parts.length > 0 ? `${device.name} 温度分布：${parts.join('，')}` : `${device.name} 暂时没有温度数据`
}

function TemperatureAxis({ device, sensors, overall, level }: {
  device: TemperatureDevice
  sensors: TemperatureSensor[]
  overall: number | null
  level: TemperatureLevel
}) {
  const [plotRef, measuredWidth] = useElementWidth()
  const plotWidth = measuredWidth || 860
  const values = sensors.map(sensor => sensor.value)
  if (overall != null) values.push(overall)
  const scale = buildAxisScale(device.kind, values)

  const entries: LabelEntry[] = []
  if (overall != null) {
    entries.push({ id: 'composite', name: '综合', value: overall, composite: true, level })
  }
  for (const [index, sensor] of sensors.entries()) {
    entries.push({
      id: `${sensor.id}-${index}`,
      name: sensor.name,
      value: sensor.value,
      composite: false,
      level: temperatureLevel(device.kind, sensor.value),
    })
  }

  const inlineLayout = layoutLabels(entries, scale, plotWidth)
  const compositeEntry = entries.find(entry => entry.composite)
  const visibleLabels = inlineLayout ?? (compositeEntry ? layoutLabels([compositeEntry], scale, plotWidth) ?? [] : [])
  const showLegend = inlineLayout === null && sensors.length > 0
  const laneCount = visibleLabels.reduce((max, label) => Math.max(max, label.lane + 1), 0)

  return <div className={styles['axis']}>
    {visibleLabels.length > 0 && <div className={styles['axis-lanes']} style={{ height: laneCount * LANE_HEIGHT }} aria-hidden="true">
      {visibleLabels.map(label => <span key={label.id} className={styles['axis-tag']} data-composite={label.composite || undefined}
        style={{ left: `${label.leftPx}px`, bottom: `${label.lane * LANE_HEIGHT}px` }}>
        <span>{label.name}</span><strong>{formatAxisValue(label.value)}</strong>
      </span>)}
    </div>}
    <div ref={plotRef} className={styles['axis-plot']} role="img" aria-label={describeAxis(device, overall, sensors)}>
      <span className={styles['axis-zone-warm']} style={{
        left: `${scale.warmPercent}%`,
        width: `${Math.max(0, scale.hotPercent - scale.warmPercent)}%`,
      }} aria-hidden="true" />
      <span className={styles['axis-zone-hot']} style={{
        left: `${scale.hotPercent}%`,
        width: `${Math.max(0, 100 - scale.hotPercent)}%`,
      }} aria-hidden="true" />
      {sensors.map((sensor, index) => <span key={`${sensor.id}-${index}`} className={styles['sensor-line']}
        style={{ left: `${scale.percent(sensor.value)}%` }}
        data-level={temperatureLevel(device.kind, sensor.value)} aria-hidden="true" />)}
      {overall != null && <span className={styles['composite-line']}
        style={{ left: `${scale.percent(overall)}%` }} data-level={level} aria-hidden="true" />}
      <span className={styles['axis-baseline']} aria-hidden="true" />
    </div>
    <div className={styles['axis-ticks']} aria-hidden="true">
      {scale.ticks.map(tick => {
        const percent = scale.percent(tick)
        const align = percent <= 0.01 ? 'start' : percent >= 99.99 ? 'end' : 'middle'
        return <span key={tick} className={styles['axis-tick']} data-align={align} style={{ left: `${percent}%` }}>
          <span>{tick}°</span>
        </span>
      })}
    </div>
    {showLegend && <ul className={styles['sensor-legend']} aria-label="细分温度测点">
      {sensors.map((sensor, index) => <li key={`${sensor.id}-${index}`}>
        <i className={styles['legend-mark']} data-level={temperatureLevel(device.kind, sensor.value)} aria-hidden="true" />
        <span>{sensor.name}</span>
        <strong>{formatTemperature(sensor.value)}</strong>
      </li>)}
    </ul>}
  </div>
}

function TemperatureCard({ device }: { device: TemperatureDevice }) {
  const validSensors = device.sensors.filter(sensor => validSensorValue(sensor.value))
  const overall = device.temperature != null && Number.isFinite(device.temperature)
    ? device.temperature
    : (validSensors.length > 0 ? Math.max(...validSensors.map(sensor => sensor.value)) : null)
  const sensors = validSensors.filter(sensor => !(
    overall != null
    && (sensor.name === '综合温度' || sensor.name === '综合')
    && Math.abs(sensor.value - overall) < 1e-9
  ))
  const level = temperatureLevel(device.kind, overall)
  return <article className={styles['device-card']} aria-label={`${deviceLabels[device.kind]} ${device.name}`}>
    <header className={styles['device-head']}>
      <div className={styles['device-ident']}>
        <span className={styles['device-kind']} data-kind={device.kind}>{deviceLabels[device.kind]}</span>
        <strong className={styles['device-name']}>{device.name}</strong>
        {device.drive_letters.length > 0 && <span className={styles['drive-letters']}>{device.drive_letters.join(' / ')}</span>}
      </div>
      <div className={styles['device-reading']}>
        <strong className={styles['reading-value']} data-level={level}>{overall == null ? '—' : formatTemperature(overall)}</strong>
        <span className={styles['level-pill']} data-level={level}>
          <i className={styles['level-dot']} aria-hidden="true" />
          {temperatureLabels[level]}
        </span>
      </div>
    </header>
    {overall == null && sensors.length === 0
      ? <div className={styles['device-empty']}>暂未读取到温度</div>
      : <TemperatureAxis device={device} sensors={sensors} overall={overall} level={level} />}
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
  const listId = useId()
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
    <section className={styles['device-list']} aria-label="温度读数" id={listId}>
      {devices.map(device => <TemperatureCard key={device.id} device={device} />)}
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
