import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { getHardwareTemperatures, requestFullHardwareTemperatures, type TemperatureDevice, type TemperatureSensor, type TemperatureSnapshot } from '@/api/hardwareTemperatures'
import { errorMessage } from '@/api/httpErrors'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'
import type { AccountSession } from '@/features/account/accountSession'
import styles from './hardwareTemperatures.module.css'

const deviceLabels: Record<TemperatureDevice['kind'], string> = { cpu: 'CPU', gpu: 'GPU', memory: '内存', storage: '硬盘', motherboard: '主板', other: '设备' }
const statusLabels = { ok: '实时', partial: '部分可用', stale: '已中断', error: '不可用', unavailable: '不可用' }
type TemperatureLevel = 'normal' | 'warm' | 'hot' | 'unavailable'

// 有读数时按最低/最高温度上下各留 5°C 并取整到 10°C，让有限版面里的读数分布更清楚；
// 没有读数时回退到 20–100°C，所有设备共用同一刻度便于纵向比较。
const DEFAULT_AXIS_MIN = 20
const DEFAULT_AXIS_MAX = 100
const AXIS_PADDING = 5
const AXIS_STEP = 10
const MIN_AXIS_SPAN = 20
const LANE_HEIGHT = 16
const LABEL_GAP = 6
const TAG_CHROME_WIDTH = 10
const TAG_VALUE_GAP = 3
const MIN_TRUNCATED_NAME_WIDTH = 6
const DEFAULT_IDENTITY_WIDTH = 300
const MIN_IDENTITY_WIDTH = 140
const MAX_IDENTITY_WIDTH = 520
const IDENTITY_WIDTH_STORAGE_KEY = 'codeyun:hardware-temperature-identity-width'

function clampIdentityWidth(width: number) {
  return Math.max(MIN_IDENTITY_WIDTH, Math.min(MAX_IDENTITY_WIDTH, Math.round(width)))
}

function initialIdentityWidth() {
  try {
    const stored = Number(localStorage.getItem(IDENTITY_WIDTH_STORAGE_KEY))
    if (Number.isFinite(stored) && stored > 0) return clampIdentityWidth(stored)
  } catch { /* optional preference */ }
  return DEFAULT_IDENTITY_WIDTH
}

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

interface AxisBounds {
  min: number
  max: number
}

interface AxisScale extends AxisBounds {
  ticks: number[]
  percent: (value: number) => number
}

function axisBoundsForValues(values: number[]): AxisBounds | null {
  if (values.length === 0) return null
  const lowest = Math.min(...values)
  const highest = Math.max(...values)
  const min = Math.max(0, Math.floor((lowest - AXIS_PADDING) / AXIS_STEP) * AXIS_STEP)
  const max = Math.ceil((highest + AXIS_PADDING) / AXIS_STEP) * AXIS_STEP
  return { min, max: max - min < MIN_AXIS_SPAN ? min + MIN_AXIS_SPAN : max }
}

function expandAxisBounds(current: AxisBounds | null, next: AxisBounds): AxisBounds {
  if (!current) return next
  if (next.min >= current.min && next.max <= current.max) return current
  return { min: Math.min(current.min, next.min), max: Math.max(current.max, next.max) }
}

function buildAxisScale({ min, max }: AxisBounds): AxisScale {
  const span = Math.max(10, max - min)
  const step = span <= 60 ? 10 : 20
  const ticks: number[] = []
  for (let tick = Math.ceil(min / step) * step; tick <= max; tick += step) ticks.push(tick)
  const percent = (value: number) => Math.min(100, Math.max(0, ((value - min) / span) * 100))
  return { min, max, ticks, percent }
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
    const primary = validSensors.find(sensor => Math.abs(sensor.value - overall) < 0.05)
    if (primary) {
      // 综合读数就是某个具体测点时，直接复用该测点作为综合项，避免重复生成同位置的“综合”标签。
      composite = { name: primary.name, value: overall }
      sensors = validSensors.filter(sensor => sensor !== primary)
    } else {
      composite = { name: '综合', value: overall }
    }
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

interface LabelMetrics extends LabelEntry {
  anchorX: number
  nameWidth: number
  valueWidth: number
}

interface LabelBox extends LabelMetrics {
  width: number
  showValue: boolean
  nameMaxWidth?: number
}

interface LabelPlacement extends LabelBox {
  left: number
  lane: number
}

function estimateTextWidth(text: string, fontSize: number) {
  let width = 0
  for (const char of text) width += /[⺀-鿿豈-﫿]/.test(char) ? fontSize * 1.05 : fontSize * 0.62
  return width
}

let measureCanvas: HTMLCanvasElement | null | undefined
let measureFontFamily = ''

function measureTextWidth(text: string, fontSize: number, fontWeight: number) {
  if (typeof document !== 'undefined') {
    if (measureCanvas === undefined) measureCanvas = document.createElement('canvas')
    const context = measureCanvas?.getContext('2d')
    if (context) {
      if (!measureFontFamily) measureFontFamily = getComputedStyle(document.body).fontFamily || 'system-ui, sans-serif'
      context.font = `${fontWeight} ${fontSize}px ${measureFontFamily}`
      return Math.ceil(context.measureText(text).width * 2) / 2
    }
  }
  return Math.ceil(estimateTextWidth(text, fontSize) * 2) / 2
}

function makeLabelBox(metrics: LabelMetrics, showValue: boolean, nameWidth = metrics.nameWidth): LabelBox {
  const allowedName = Math.max(0, Math.min(metrics.nameWidth, nameWidth))
  const truncated = allowedName < metrics.nameWidth - 0.25
  return {
    ...metrics,
    showValue,
    ...(truncated ? { nameMaxWidth: allowedName } : {}),
    width: TAG_CHROME_WIDTH + allowedName + (showValue ? TAG_VALUE_GAP + metrics.valueWidth : 0),
  }
}

function requiredLaneWidth(items: LabelBox[]) {
  return items.reduce((sum, item) => sum + item.width, 0) + Math.max(0, items.length - 1) * LABEL_GAP
}

// 固定顺序的一行标签：在保持左右顺序和不重叠的前提下，用保序回归找离各自刻度最近的排布。
function layoutSingleLane(items: LabelBox[], width: number): Array<LabelBox & { left: number }> {
  const offsets: number[] = [0]
  for (let index = 1; index < items.length; index += 1) {
    offsets[index] = offsets[index - 1]
      + (items[index - 1].width + items[index].width) / 2
      + LABEL_GAP
  }
  const targets = items.map((item, index) => {
    const left = Math.min(width - item.width, Math.max(0, item.anchorX - item.width / 2))
    return left + item.width / 2 - offsets[index]
  })
  const blocks: Array<{ sum: number; count: number }> = []
  for (const target of targets) {
    blocks.push({ sum: target, count: 1 })
    while (blocks.length > 1) {
      const last = blocks[blocks.length - 1]
      const previous = blocks[blocks.length - 2]
      if (previous.sum / previous.count <= last.sum / last.count) break
      previous.sum += last.sum
      previous.count += last.count
      blocks.pop()
    }
  }
  const fitted: number[] = []
  for (const block of blocks) {
    const value = block.sum / block.count
    for (let count = 0; count < block.count; count += 1) fitted.push(value)
  }
  const lefts = fitted.map((value, index) => value + offsets[index] - items[index].width / 2)
  const firstLeft = lefts[0]
  const lastRight = lefts[lefts.length - 1] + items[items.length - 1].width
  const shift = firstLeft < 0 ? -firstLeft : (lastRight > width ? width - lastRight : 0)
  return items.map((item, index) => ({ ...item, left: lefts[index] + shift }))
}

// 只在空间不够时按比例截断名称；即使缩到一个字母也尽量保留温度，完整内容由悬浮提示展示。
function fitTruncatedSide(items: LabelMetrics[], sideWidth: number, showValue: boolean): LabelBox[] | null {
  if (items.length === 0) return []
  const gaps = Math.max(0, items.length - 1) * LABEL_GAP
  const fixedTotal = items.reduce(
    (sum, item) => sum + TAG_CHROME_WIDTH + (showValue ? TAG_VALUE_GAP + item.valueWidth : 0),
    0,
  )
  const bases = items.map(item => Math.min(item.nameWidth, MIN_TRUNCATED_NAME_WIDTH))
  const baseTotal = bases.reduce((sum, width) => sum + width, 0)
  if (fixedTotal + gaps + baseTotal > sideWidth + 0.01) return null
  const capacityTotal = items.reduce((sum, item, index) => sum + Math.max(0, item.nameWidth - bases[index]), 0)
  if (capacityTotal <= 0.01) return items.map(item => makeLabelBox(item, showValue))
  const availableNames = sideWidth - gaps - fixedTotal
  const ratio = Math.min(1, Math.max(0, (availableNames - baseTotal) / capacityTotal))
  const boxes = items.map((item, index) => {
    const capacity = Math.max(0, item.nameWidth - bases[index])
    const allowed = Math.floor((bases[index] + capacity * ratio) * 2) / 2
    return makeLabelBox(item, showValue, allowed)
  })
  return requiredLaneWidth(boxes) <= sideWidth + 0.01 ? boxes : null
}

function fitSide(items: LabelMetrics[], sideWidth: number): LabelBox[] | null {
  if (items.length === 0) return []
  for (const showValue of [true, false]) {
    const full = items.map(item => makeLabelBox(item, showValue))
    if (requiredLaneWidth(full) <= sideWidth + 0.01) return full
    // 名称放不下时先截断名称保留温度，悬浮提示仍可查看完整名称。
    const truncated = fitTruncatedSide(items, sideWidth, showValue)
    if (truncated) return truncated
  }
  return null
}

// 综合标签固定在自身刻度竖线正上方；其余标签严格按刻度所在侧排列，空间不足时只截断名称，不跨过综合标签。
function layoutPinnedComposite(
  composite: LabelBox,
  leftItems: LabelMetrics[],
  rightItems: LabelMetrics[],
  width: number,
): LabelPlacement[] | null {
  const compositeLeft = Math.min(width - composite.width, Math.max(0, composite.anchorX - composite.width / 2))
  const leftWidth = Math.max(0, compositeLeft - LABEL_GAP)
  const rightStart = compositeLeft + composite.width + LABEL_GAP
  const rightWidth = Math.max(0, width - rightStart)
  const leftBoxes = fitSide(leftItems, leftWidth)
  const rightBoxes = fitSide(rightItems, rightWidth)
  if (!leftBoxes || !rightBoxes) return null
  const leftPlaced = leftBoxes.length > 0 ? layoutSingleLane(leftBoxes, leftWidth) : []
  const rightPlaced = rightBoxes.length > 0
    ? layoutSingleLane(rightBoxes.map(item => ({ ...item, anchorX: item.anchorX - rightStart })), rightWidth)
      .map((item, index) => ({ ...item, anchorX: rightBoxes[index]!.anchorX, left: item.left + rightStart }))
    : []
  return [
    ...leftPlaced,
    { ...composite, left: compositeLeft },
    ...rightPlaced,
  ].map(item => ({ ...item, lane: 0 }))
}

// 坐标标签始终只占一行：综合标签固定居中，左右标签保持各自的左右顺序；
// 空间足够时显示完整标题和温度，不够时先截断标题，完整名称和温度在悬浮时展示。
function layoutLabels(entries: LabelEntry[], scale: AxisScale, width: number): LabelPlacement[] {
  if (entries.length === 0) return []
  const ordered: LabelMetrics[] = entries
    .map(entry => ({
      ...entry,
      anchorX: (scale.percent(entry.value) / 100) * width,
      nameWidth: measureTextWidth(entry.name, 10.5, 500),
      valueWidth: measureTextWidth(formatTemperature(entry.value), 10.5, 500),
    }))
    .sort((a, b) => a.anchorX - b.anchorX || Number(b.composite) - Number(a.composite) || a.id.localeCompare(b.id))
  const composite = ordered.find(item => item.composite)
  if (!composite) {
    for (const showValue of [true, false]) {
      const boxes = ordered.map(item => makeLabelBox(item, showValue))
      if (requiredLaneWidth(boxes) <= width + 0.01) {
        return layoutSingleLane(boxes, width).map(item => ({ ...item, lane: 0 }))
      }
    }
    return []
  }
  const maxCompositeName = width - TAG_CHROME_WIDTH - TAG_VALUE_GAP - composite.valueWidth
  const compositeBox = makeLabelBox(composite, true, Math.min(composite.nameWidth, Math.max(0, maxCompositeName)))
  const compositeIndex = ordered.indexOf(composite)
  const pinned = layoutPinnedComposite(
    compositeBox,
    ordered.slice(0, compositeIndex),
    ordered.slice(compositeIndex + 1),
    width,
  )
  if (pinned) return pinned
  return layoutSingleLane([compositeBox], width).map(item => ({ ...item, lane: 0 }))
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
  const thresholds = thresholdsFor(device.kind)
  const warmPercent = scale.percent(thresholds.warm)
  const hotPercent = scale.percent(thresholds.hot)
  const labelsHeight = inlineLayout.length > 0 ? LANE_HEIGHT : 0
  const leaders = inlineLayout.filter(label => Math.abs(label.left + label.width / 2 - label.anchorX) > 6)
  const labelsRef = useRef<HTMLDivElement | null>(null)
  const compositeLabel = inlineLayout.find(label => label.composite)
  const compositeKey = compositeLabel
    ? `${compositeLabel.id}|${compositeLabel.name}|${compositeLabel.value}|${compositeLabel.showValue}|${compositeLabel.nameMaxWidth ?? ''}`
    : ''
  const [measuredComposite, setMeasuredComposite] = useState<{ key: string; width: number } | null>(null)
  useLayoutEffect(() => {
    if (!compositeKey) return
    const node = labelsRef.current?.querySelector<HTMLElement>('[data-axis-tag][data-composite="true"]')
    const width = node?.getBoundingClientRect().width ?? 0
    if (width <= 0) return
    setMeasuredComposite(previous => previous && previous.key === compositeKey && Math.abs(previous.width - width) < 0.25
      ? previous
      : { key: compositeKey, width })
  }, [compositeKey, plotWidth])

  return <div className={styles['axis']}>
    <div className={styles['axis-bands']} aria-hidden="true">
      {thresholds.warm < scale.max && <span className={styles['axis-zone-warm']} style={{
        left: `${warmPercent}%`,
        width: `${Math.max(0, hotPercent - warmPercent)}%`,
      }} />}
      {thresholds.hot < scale.max && <span className={styles['axis-zone-hot']} style={{
        left: `${hotPercent}%`,
        width: `${Math.max(0, 100 - hotPercent)}%`,
      }} />}
    </div>
    {leaders.length > 0 && <svg className={styles['axis-leaders']} aria-hidden="true">
      {leaders.map(label => <line key={label.id}
        x1={label.left + label.width / 2}
        y1={labelsHeight - label.lane * LANE_HEIGHT}
        x2={label.anchorX}
        y2={labelsHeight + 3} />)}
    </svg>}
    <div ref={labelsRef} className={styles['axis-labels']} style={{ height: labelsHeight }} aria-hidden="true">
      {inlineLayout.map(label => {
        const center = label.left + label.width / 2
        const tipAlign = center < 96 ? 'start' : (center > plotWidth - 96 ? 'end' : 'middle')
        const renderedWidth = label.composite && measuredComposite?.key === compositeKey ? measuredComposite.width : label.width
        const clampInset = Math.max(0, renderedWidth / 2 - 6)
        const position = label.composite
          ? {
              left: `clamp(${clampInset}px, ${label.anchorX}px, calc(100% - ${clampInset}px))`,
              transform: 'translateX(-50%)',
              bottom: 0,
            }
          : { left: `${label.left}px`, bottom: 0 }
        return <span key={label.id} className={styles['axis-tag']} data-axis-tag="" data-composite={label.composite || undefined}
          data-truncated={label.nameMaxWidth !== undefined || undefined}
          data-tip-align={tipAlign} style={position}>
          <span className={styles['axis-tag-label']}
            style={label.nameMaxWidth !== undefined ? { maxWidth: `${label.nameMaxWidth}px` } : undefined}>{label.name}</span>
          {label.showValue && <span className={styles['axis-tag-value']}>{formatTemperature(label.value)}</span>}
          <span className={styles['axis-tag-tip']}>{label.name} {formatTemperature(label.value)}</span>
        </span>
      })}
    </div>
    <div ref={plotRef} className={styles['axis-plot']} role="img" aria-label={describeAxis(prepared)}>
      <div className={styles['axis-grid']} aria-hidden="true">
        {scale.ticks.map(tick => <span key={tick} className={styles['axis-grid-line']}
          style={{ left: `${scale.percent(tick)}%` }} />)}
      </div>
      {sensors.map((sensor, index) => <span key={`${sensor.id}-${index}`} className={styles['sensor-line']}
        style={{ left: `${scale.percent(sensor.value)}%` }} aria-hidden="true" />)}
      {composite && <span className={styles['composite-line']}
        style={{ left: `${scale.percent(composite.value)}%` }} data-level={level} aria-hidden="true" />}
      <span className={styles['axis-baseline']} aria-hidden="true" />
    </div>
  </div>
}

function TemperatureScale({ scale }: { scale: AxisScale }) {
  return <div className={styles['scale-row']} aria-hidden="true">
    <span className={styles['scale-caption']}>温度刻度</span>
    <div className={styles['scale-track']}>
      {scale.ticks.map(tick => {
        const percent = scale.percent(tick)
        const align = percent <= 0.01 ? 'start' : (percent >= 99.99 ? 'end' : 'middle')
        return <span key={tick} className={styles['scale-tick']} data-align={align} style={{ left: `${percent}%` }}>{tick}°</span>
      })}
    </div>
  </div>
}

function orderPreparedDevices(prepared: PreparedDevice[]) {
  const storage = prepared
    .filter(item => item.device.kind === 'storage')
    .sort((a, b) => {
      const aLetter = a.device.drive_letters[0] ?? ''
      const bLetter = b.device.drive_letters[0] ?? ''
      if (aLetter && !bLetter) return -1
      if (!aLetter && bLetter) return 1
      return aLetter.localeCompare(bLetter, 'en') || a.device.name.localeCompare(b.device.name)
    })
  let storageIndex = 0
  return prepared.map(item => item.device.kind === 'storage' ? storage[storageIndex++] : item)
}

function TemperatureRow({ prepared, scale }: { prepared: PreparedDevice; scale: AxisScale }) {
  const { device } = prepared
  const empty = !prepared.composite && prepared.sensors.length === 0
  return <article className={styles['device-row']} data-empty={empty || undefined} aria-label={`${deviceLabels[device.kind]} ${device.name}`}>
    <div className={styles['device-ident']}>
      <div className={styles['device-title']}>
        <span className={styles['device-kind']} data-kind={device.kind}>
          {deviceLabels[device.kind]}
          {device.drive_letters.length > 0 && <span className={styles['drive-letters']}>{device.drive_letters.join(' / ')}</span>}
        </span>
        <strong className={styles['device-name']} title={device.name}>{device.name}</strong>
      </div>
    </div>
    <TemperatureAxis prepared={prepared} scale={scale} />
  </article>
}

export default function HardwareTemperatures({ account }: { account: AccountSession }) {
  const [snapshot, setSnapshot] = useState<TemperatureSnapshot>()
  const [readError, setReadError] = useState('')
  const [elevating, setElevating] = useState(false)
  const [elevationNotice, setElevationNotice] = useState<{ message: string; error?: boolean }>()
  const [identityWidth, setIdentityWidth] = useState(initialIdentityWidth)
  const [axisBounds, setAxisBounds] = useState<AxisBounds | null>(null)
  const identityDrag = useRef<{ pointerId: number; startX: number; startWidth: number } | null>(null)
  const elevation = useRef<{ controller: AbortController; timer?: number } | null>(null)
  useEffect(() => {
    try { localStorage.setItem(IDENTITY_WIDTH_STORAGE_KEY, String(identityWidth)) } catch { /* optional preference */ }
  }, [identityWidth])

  function startIdentityResize(event: React.PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) return
    identityDrag.current = { pointerId: event.pointerId, startX: event.clientX, startWidth: identityWidth }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function moveIdentityResize(event: React.PointerEvent<HTMLButtonElement>) {
    const drag = identityDrag.current
    if (!drag || drag.pointerId !== event.pointerId) return
    setIdentityWidth(clampIdentityWidth(drag.startWidth + event.clientX - drag.startX))
  }

  function keyIdentityResize(event: React.KeyboardEvent<HTMLButtonElement>) {
    const step = event.shiftKey ? 24 : 8
    if (event.key === 'ArrowLeft') setIdentityWidth(width => clampIdentityWidth(width - step))
    else if (event.key === 'ArrowRight') setIdentityWidth(width => clampIdentityWidth(width + step))
    else if (event.key === 'Home') setIdentityWidth(MIN_IDENTITY_WIDTH)
    else if (event.key === 'End') setIdentityWidth(MAX_IDENTITY_WIDTH)
    else return
    event.preventDefault()
  }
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
  const { loading, refresh } = useCatalogPolling(read, 5000)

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
  const preparedDevices = orderPreparedDevices(devices.map(prepareDevice))
  const scaleValues: number[] = []
  for (const prepared of preparedDevices) {
    for (const sensor of prepared.sensors) scaleValues.push(sensor.value)
    if (prepared.composite) scaleValues.push(prepared.composite.value)
  }
  const desiredBounds = axisBoundsForValues(scaleValues)
  const effectiveBounds = desiredBounds
    ? expandAxisBounds(axisBounds, desiredBounds)
    : axisBounds ?? { min: DEFAULT_AXIS_MIN, max: DEFAULT_AXIS_MAX }
  const desiredMin = desiredBounds?.min
  const desiredMax = desiredBounds?.max
  useEffect(() => {
    if (desiredMin === undefined || desiredMax === undefined) return
    setAxisBounds(previous => expandAxisBounds(previous, { min: desiredMin, max: desiredMax }))
  }, [desiredMin, desiredMax])
  const scale = buildAxisScale(effectiveBounds)
  const statusMessage = devices.length > 0 && status !== 'ok' ? snapshot?.message : ''
  const listId = useId()
  const helpId = useId()
  return <div className={styles['temperature-section']}>
    <header className={styles['page-header']}>
      <div><h2>设备温度</h2></div>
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
    <div className={styles['temperature-board']} style={{ '--identity-width': `${identityWidth}px` } as React.CSSProperties}>
      {preparedDevices.length > 0 && <>
        <TemperatureScale scale={scale} />
        <button type="button" className={styles['column-resizer']} role="separator"
          aria-label="调整标题列宽度" aria-orientation="vertical"
          aria-valuemin={MIN_IDENTITY_WIDTH} aria-valuemax={MAX_IDENTITY_WIDTH} aria-valuenow={identityWidth}
          title="拖拽调整标题列宽度，双击恢复默认"
          onPointerDown={startIdentityResize} onPointerMove={moveIdentityResize}
          onLostPointerCapture={() => { identityDrag.current = null }}
          onDoubleClick={() => setIdentityWidth(DEFAULT_IDENTITY_WIDTH)}
          onKeyDown={keyIdentityResize} />
      </>}
      <section className={styles['device-list']} aria-label="温度读数" id={listId}>
        {preparedDevices.map(prepared => <TemperatureRow key={prepared.device.id} prepared={prepared} scale={scale} />)}
        {!preparedDevices.length && <div className={styles['empty-state']}>
          {snapshot?.message || readError || (loading ? '正在读取本机温度…' : '暂时没有可用的温度数据')}
        </div>}
      </section>
    </div>
    {elevationNotice && <p className={styles['status-note']} role={elevationNotice.error ? 'alert' : 'status'}>
      {elevationNotice.message}
    </p>}
  </div>
}
