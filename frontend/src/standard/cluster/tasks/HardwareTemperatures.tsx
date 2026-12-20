import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { getHardwareTemperatures, requestFullHardwareTemperatures, type TemperatureDevice, type TemperatureSensor, type TemperatureSnapshot } from '@/api/hardwareTemperatures'
import { errorMessage } from '@/api/httpErrors'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'
import type { AccountSession } from '@/features/account/accountSession'
import styles from './hardwareTemperatures.module.css'

const deviceLabels: Record<TemperatureDevice['kind'], string> = { cpu: 'CPU', gpu: 'GPU', storage: '硬盘', motherboard: '主板', other: '设备' }
const statusLabels = { ok: '实时', partial: '部分可用', stale: '已中断', error: '不可用', unavailable: '不可用' }
type TemperatureLevel = 'normal' | 'warm' | 'hot' | 'unavailable'

// 常见 CPU/GPU 的 Tjmax 在 95–105°C，100°C 作为默认上限可以覆盖正常读数；
// 极端读数超过上限时按 10°C 向上扩展，所有设备共用同一刻度便于纵向比较。
const DEFAULT_AXIS_MIN = 20
const DEFAULT_AXIS_MAX = 100
const LANE_HEIGHT = 20
const LABEL_GAP = 8
const MAX_INLINE_LANES = 3
const LANE_COST = 45
const MAX_LABEL_SHIFT = 120

function formatTemperature(value: number) {
  return `${value.toFixed(Number.isInteger(value) ? 0 : 1)}°C`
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
}

function buildAxisScale(values: number[]): AxisScale {
  let min = DEFAULT_AXIS_MIN
  let max = DEFAULT_AXIS_MAX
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
  return { ticks, percent }
}

interface CompositeReading {
  name: string
  value: number
}

interface PreparedDevice {
  device: TemperatureDevice
  sensors: TemperatureSensor[]
  composite: CompositeReading | null
  level: TemperatureLevel
}

function isCompositeSensor(sensor: TemperatureSensor) {
  return sensor.name === '综合温度' || sensor.name === '综合'
}

function prepareDevice(device: TemperatureDevice): PreparedDevice {
  const validSensors = device.sensors.filter(sensor => validSensorValue(sensor.value))
  const explicitComposite = validSensors.find(isCompositeSensor)
  let sensors = validSensors
  let composite: CompositeReading | null = null
  if (explicitComposite) {
    composite = { name: explicitComposite.name, value: explicitComposite.value }
    sensors = validSensors.filter(sensor => sensor !== explicitComposite)
  } else if (validSensors.length === 1) {
    // 只有一个测点时它本身就是设备的综合读数，不再重复生成“综合”标签。
    composite = { name: validSensors[0].name, value: validSensors[0].value }
    sensors = []
  } else if (validSensors.length > 1) {
    const overall = device.temperature != null && Number.isFinite(device.temperature)
      ? device.temperature
      : Math.max(...validSensors.map(sensor => sensor.value))
    composite = { name: '综合', value: overall }
  } else if (device.temperature != null && Number.isFinite(device.temperature)) {
    composite = { name: '综合', value: device.temperature }
  }
  return {
    device,
    sensors,
    composite,
    level: temperatureLevel(device.kind, composite?.value ?? null),
  }
}

interface LabelEntry {
  id: string
  name: string
  value: number
  composite: boolean
}

interface LabelPlacement extends LabelEntry {
  left: number
  lane: number
  width: number
  anchorX: number
}

function estimateTextWidth(text: string, fontSize: number) {
  let width = 0
  for (const char of text) width += /[⺀-鿿豈-﫿]/.test(char) ? fontSize * 1.05 : fontSize * 0.62
  return width
}

function estimateLabelWidth(entry: LabelEntry) {
  return Math.ceil(estimateTextWidth(entry.name, entry.composite ? 11.5 : 11) + estimateTextWidth(formatTemperature(entry.value), 12) + 20)
}

function bestLanePosition(lane: LabelPlacement[], labelWidth: number, anchorX: number, width: number): number | null {
  if (width <= labelWidth) return 0
  const desiredLeft = Math.min(width - labelWidth, Math.max(0, anchorX - labelWidth / 2))
  const candidates = [desiredLeft, 0, width - labelWidth]
  for (const item of lane) {
    candidates.push(item.left - LABEL_GAP - labelWidth, item.left + item.width + LABEL_GAP)
  }
  let best: number | null = null
  for (const raw of candidates) {
    if (raw < -0.01 || raw + labelWidth > width + 0.01) continue
    const left = Math.min(width - labelWidth, Math.max(0, raw))
    const conflicts = lane.some(item => !(
      left + labelWidth + LABEL_GAP <= item.left + 0.01
      || left >= item.left + item.width + LABEL_GAP - 0.01
    ))
    if (conflicts) continue
    if (best == null || Math.abs(left - desiredLeft) < Math.abs(best - desiredLeft)) best = left
  }
  return best
}

// 标签优先水平让位，并用引线指回真实刻度位置；局部挤不下时再向上分层。
function layoutLabels(entries: LabelEntry[], scale: AxisScale, width: number): LabelPlacement[] | null {
  const ordered = entries
    .map(entry => ({
      ...entry,
      width: estimateLabelWidth(entry),
      anchorX: (scale.percent(entry.value) / 100) * width,
    }))
    .sort((a, b) => a.anchorX - b.anchorX || Number(b.composite) - Number(a.composite))
  const lanes: LabelPlacement[][] = []
  const maxShift = Math.min(MAX_LABEL_SHIFT, width * 0.3)
  for (const entry of ordered) {
    let best: LabelPlacement | null = null
    let bestCost = Infinity
    const laneLimit = Math.min(MAX_INLINE_LANES, lanes.length + 1)
    for (let laneIndex = 0; laneIndex < laneLimit; laneIndex++) {
      const lane = lanes[laneIndex] ?? []
      const left = bestLanePosition(lane, entry.width, entry.anchorX, width)
      if (left == null) continue
      const shift = Math.abs(left + entry.width / 2 - entry.anchorX)
      if (shift > maxShift) continue
      const cost = shift + laneIndex * LANE_COST
      if (cost < bestCost) {
        bestCost = cost
        best = { ...entry, left, lane: laneIndex, width: entry.width }
      }
    }
    if (!best) return null
    if (!lanes[best.lane]) lanes[best.lane] = []
    lanes[best.lane].push(best)
  }
  return lanes.flat()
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

function describeAxis(prepared: PreparedDevice) {
  const { device, composite, sensors } = prepared
  const parts: string[] = []
  if (composite) parts.push(`${composite.name} ${formatTemperature(composite.value)}`)
  for (const sensor of sensors) parts.push(`${sensor.name} ${formatTemperature(sensor.value)}`)
  return parts.length > 0 ? `${device.name} 温度分布：${parts.join('，')}` : `${device.name} 暂时没有温度数据`
}

function TemperatureAxis({ prepared, scale }: { prepared: PreparedDevice; scale: AxisScale }) {
  const { device, sensors, composite, level } = prepared
  const [plotRef, measuredWidth] = useElementWidth()
  const plotWidth = measuredWidth || 640

  const entries: LabelEntry[] = []
  if (composite) {
    entries.push({ id: 'composite', name: composite.name, value: composite.value, composite: true })
  }
  for (const [index, sensor] of sensors.entries()) {
    entries.push({ id: `${sensor.id}-${index}`, name: sensor.name, value: sensor.value, composite: false })
  }

  const inlineLayout = layoutLabels(entries, scale, plotWidth)
  const labelLanes = inlineLayout
    ? inlineLayout.reduce((max, label) => Math.max(max, label.lane + 1), 0)
    : (entries.length > 0 ? MAX_INLINE_LANES : 0)
  const thresholds = thresholdsFor(device.kind)
  const warmPercent = scale.percent(thresholds.warm)
  const hotPercent = scale.percent(thresholds.hot)
  const labelsHeight = labelLanes * LANE_HEIGHT
  const leaders = inlineLayout
    ? inlineLayout.filter(label => Math.abs(label.left + label.width / 2 - label.anchorX) > 6)
    : []

  return <div className={styles['axis']}>
    <div className={styles['axis-bands']} aria-hidden="true">
      <span className={styles['axis-zone-warm']} style={{
        left: `${warmPercent}%`,
        width: `${Math.max(0, hotPercent - warmPercent)}%`,
      }} />
      <span className={styles['axis-zone-hot']} style={{
        left: `${hotPercent}%`,
        width: `${Math.max(0, 100 - hotPercent)}%`,
      }} />
    </div>
    {leaders.length > 0 && <svg className={styles['axis-leaders']} aria-hidden="true">
      {leaders.map(label => <line key={label.id}
        x1={label.left + label.width / 2}
        y1={labelsHeight - label.lane * LANE_HEIGHT}
        x2={label.anchorX}
        y2={labelsHeight + 13} />)}
    </svg>}
    <div className={styles['axis-labels']} style={{ height: labelsHeight }} aria-hidden="true">
      {inlineLayout
        ? inlineLayout.map(label => <span key={label.id} className={styles['axis-tag']} data-composite={label.composite || undefined}
          style={{ left: `${label.left}px`, bottom: `${label.lane * LANE_HEIGHT}px` }}>
          <span>{label.name}</span><strong>{formatTemperature(label.value)}</strong>
        </span>)
        : entries.length > 0 && <div className={styles['axis-chips']}>
          {entries.map(entry => <span key={entry.id} className={styles['axis-chip']} data-composite={entry.composite || undefined}>
            <span>{entry.name}</span><strong>{formatTemperature(entry.value)}</strong>
          </span>)}
        </div>}
    </div>
    <div ref={plotRef} className={styles['axis-plot']} role="img" aria-label={describeAxis(prepared)}>
      {sensors.map((sensor, index) => <span key={`${sensor.id}-${index}`} className={styles['sensor-line']}
        style={{ left: `${scale.percent(sensor.value)}%` }} aria-hidden="true" />)}
      {composite && <span className={styles['composite-line']}
        style={{ left: `${scale.percent(composite.value)}%` }} data-level={level} aria-hidden="true" />}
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
  </div>
}

function TemperatureRow({ prepared, scale }: { prepared: PreparedDevice; scale: AxisScale }) {
  const { device } = prepared
  const empty = !prepared.composite && prepared.sensors.length === 0
  return <article className={styles['device-row']} data-empty={empty || undefined} aria-label={`${deviceLabels[device.kind]} ${device.name}`}>
    <div className={styles['device-ident']}>
      <div className={styles['device-title']}>
        <span className={styles['device-kind']} data-kind={device.kind}>{deviceLabels[device.kind]}</span>
        <strong className={styles['device-name']}>{device.name}</strong>
      </div>
      {device.drive_letters.length > 0 && <span className={styles['drive-letters']}>{device.drive_letters.join(' / ')}</span>}
    </div>
    <TemperatureAxis prepared={prepared} scale={scale} />
  </article>
}

export default function HardwareTemperatures({ account }: { account: AccountSession }) {
  const [snapshot, setSnapshot] = useState<TemperatureSnapshot>()
  const [readError, setReadError] = useState('')
  const [elevating, setElevating] = useState(false)
  const [elevationNotice, setElevationNotice] = useState<{ message: string; error?: boolean }>()
  const elevation = useRef<{ controller: AbortController; timer?: number } | null>(null)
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
    const request: { controller: AbortController; timer?: number } = { controller: new AbortController() }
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
  const preparedDevices = devices.map(prepareDevice)
  const scaleValues: number[] = []
  for (const prepared of preparedDevices) {
    for (const sensor of prepared.sensors) scaleValues.push(sensor.value)
    if (prepared.composite) scaleValues.push(prepared.composite.value)
  }
  const scale = buildAxisScale(scaleValues)
  const statusMessage = devices.length > 0 && status !== 'ok' ? snapshot?.message : ''
  const listId = useId()
  const helpId = useId()
  return <div className={styles['temperature-section']}>
    <header className={styles['page-header']}>
      <div><h2>设备温度</h2><p>CodeYun 本机采集 · CPU、GPU 与硬盘当前温度</p></div>
      <div className={styles['live-state']} data-status={status}>
        <span className={styles['state-dot']} aria-hidden="true" />
        <span>{statusLabels[status]}</span>
        {statusMessage && <span className={styles['status-help']}>
          <button type="button" className={styles['status-help-button']} aria-label="查看状态说明" aria-describedby={helpId}>
            <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
              <circle cx="8" cy="8" r="6.25" fill="none" stroke="currentColor" strokeWidth="1.3" />
              <path d="M8 7.2v4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
              <circle cx="8" cy="4.9" r="0.85" fill="currentColor" />
            </svg>
          </button>
          <span id={helpId} role="tooltip" className={styles['status-popover']}>{statusMessage}</span>
        </span>}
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
      {preparedDevices.map(prepared => <TemperatureRow key={prepared.device.id} prepared={prepared} scale={scale} />)}
      {!preparedDevices.length && <div className={styles['empty-state']}>
        {snapshot?.message || readError || (loading ? '正在读取本机温度…' : '暂时没有可用的温度数据')}
      </div>}
    </section>
    {elevationNotice && <p className={styles['status-note']} role={elevationNotice.error ? 'alert' : 'status'}>
      {elevationNotice.message}
    </p>}
  </div>
}
