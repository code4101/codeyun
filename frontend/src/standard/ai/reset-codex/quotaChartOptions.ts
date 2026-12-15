import type { LineChartData } from './chartTypes'
import { buildPaceSegmentItems, NEUTRAL_PACE_COLOR } from './chartPaces.ts'

// Build the same history and cycle references as the Lingnet quota chart from its shared data contract.
function formatClock(value: string | number) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return value
  }
  const pad = (input: number) => String(input).padStart(2, '0')
  // 与页面其它读数一致：今年的记录省掉年份，跨年时才补上。
  const year = date.getFullYear() === new Date().getFullYear() ? '' : `${date.getFullYear()}/`
  return `${year}${date.getMonth() + 1}/${date.getDate()} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function formatValue(value: number, unit: string) {
  if (unit === '%') return `${value}%`
  const rounded = Math.round(value)
  return `${rounded < 0 ? '-' : ''}${unit}${Math.abs(rounded)}`
}

const DAY_MS = 24 * 60 * 60 * 1000
// Two Codex periods rounded out to local midnight span a full 15 days.
const WEEKDAY_MAX_SPAN_MS = 16 * DAY_MS

function atLocalDay(base: number, offsetDays: number) {
  const date = new Date(base)
  date.setHours(0, 0, 0, 0)
  date.setDate(date.getDate() + offsetDays)
  return date.getTime()
}

// Every Monday gets a tick, and the days between are filled at a steady step that
// is kept clear of the Mondays, so the axis stays readable without dropping one.
function buildWeekdayTicks(start: number, end: number) {
  const totalDays = Math.max(0, Math.round((end - start) / DAY_MS))
  const step = totalDays > 20 ? 3 : 2
  const mondays = new Set<number>()
  for (let offset = 0; offset <= totalDays; offset += 1) {
    const day = atLocalDay(start, offset)
    if (new Date(day).getDay() === 1) {
      mondays.add(day)
    }
  }
  const ticks = new Set<number>(mondays)
  for (let offset = 0; offset <= totalDays; offset += step) {
    const day = atLocalDay(start, offset)
    const touchesMonday = [...mondays].some((monday) => Math.abs(monday - day) <= DAY_MS)
    if (!touchesMonday) {
      ticks.add(day)
    }
  }
  ticks.add(end)
  return [...ticks].sort((a, b) => a - b)
}

export function quotaChartOptions(data: LineChartData | null) {
  if (!data || !data.windowStart || !data.windowEnd || !data.points.length) {
    return null
  }
  const start = new Date(data.windowStart).getTime()
  const end = new Date(data.windowEnd).getTime()
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
    return null
  }
  const unit = data.unit ?? '%'
  // Only annotate Mondays on short windows; long spans use a coarser axis
  // interval where the weekday would just add noise. The two-period Codex view
  // rounds to a full 15 days once the axis snaps to local midnight, so the
  // cutoff has to clear that.
  const span = end - start
  const showWeekday = span <= WEEKDAY_MAX_SPAN_MS
  const weekdayTicks = showWeekday ? buildWeekdayTicks(start, end) : []

  // Keep the first measured point after a gap, even when another cycle was measured that day.
  function dailyDots(source: { time: number; value: number | null }[]) {
    const seenDays = new Set<string>()
    const result: [number, number][] = []
    let segmentStart = true
    for (const point of source) {
      if (point.value === null) {
        segmentStart = true
        continue
      }
      const date = new Date(point.time)
      const key = `${date.getFullYear()}/${date.getMonth()}/${date.getDate()}`
      if (segmentStart || !seenDays.has(key)) {
        seenDays.add(key)
        result.push([point.time, point.value])
      }
      segmentStart = false
    }
    return result
  }

  const points = data.points
    .map((point) => ({ time: new Date(point.at).getTime(), value: point.value }))
    .filter((point) => Number.isFinite(point.time))
    .sort((a, b) => a.time - b.time)
  const dotData = dailyDots(points)
  // The latest reading is the number shown above the chart; keep it visible
  // even when an earlier reading on the same local day already owns the dot.
  const latest = [...points].reverse().find((point) => point.value !== null)
  if (latest && !dotData.some(([time]) => time === latest.time)) {
    dotData.push([latest.time, latest.value as number])
  }

  const yMax = typeof data.max === 'number' ? data.max : undefined
  const resetTime = data.resetAt ? new Date(data.resetAt).getTime() : NaN

  // Even-burn reference: one dashed line per reset cycle, drawn from that cycle's
  // own start (100%) to its reset (0%). Cycles differ in start and reset, so the
  // previous cycle's end is never reused as a start. Windows without a reset
  // period (DeepSeek balance) carry no paces.
  // An early reset clips the old line at the new start, keeping its old slope.
  // A same-color dot marks each forecast's real current remaining value. This is
  // especially important on a month-long axis: a five-hour projection is only a
  // few pixels wide, so without its anchor it looks like an unlabeled vertical.
  const paceSeries: Record<string, unknown>[] = []
  const paceStartDots: Record<string, unknown>[] = []
  for (const segment of buildPaceSegmentItems(data.paces ?? [])) {
    const color = segment.pace.color ?? NEUTRAL_PACE_COLOR
    paceSeries.push({
      type: 'line',
      silent: true,
      showSymbol: false,
      smooth: false,
      lineStyle: { color, width: 1, type: 'dashed' },
      itemStyle: { color },
      tooltip: { show: false },
      data: segment.data,
    })
    // Only a partial limit needs a horizontal floor: it shows how far that
    // local allowance can fall. Whole-window references already end on y=0,
    // and a clipped whole-window segment must not turn its intermediate value
    // into a false local floor.
    const [startPoint, endPoint] = segment.data
    if (segment.pace.showFloor && endPoint[1] !== 0) {
      paceSeries.push({
        type: 'line',
        silent: true,
        showSymbol: false,
        smooth: false,
        lineStyle: { color, width: 1 },
        itemStyle: { color },
        tooltip: { show: false },
        data: [[startPoint[0], endPoint[1]], endPoint],
      })
    }
    if (segment.data[0]![0] === Date.parse(segment.pace.startAt)) {
      paceStartDots.push({
        type: 'scatter',
        symbolSize: 5,
        itemStyle: { color, borderColor: '#fff', borderWidth: 1 },
        tooltip: { show: false },
        z: 5,
        data: [[segment.data[0]![0], segment.data[0]![1]]],
      })
    }
  }

  const markLine = Number.isFinite(resetTime)
    ? {
        symbol: 'none',
        silent: true,
        lineStyle: { color: '#cbd5e1', type: 'dashed', width: 1 },
        label: { show: false },
        data: [{ xAxis: resetTime }],
      }
    : undefined

  const measuredSeries = (data.series ?? []).map(line => ({
    type: 'line',
    showSymbol: false,
    smooth: false,
    itemStyle: { color: line.color },
    lineStyle: { color: line.color, width: 1.5, type: line.dashed ? 'dashed' : 'solid' },
    data: line.points
      .map(point => ({ time: new Date(point.at).getTime(), value: point.value }))
      .filter(point => Number.isFinite(point.time))
      .sort((a, b) => a.time - b.time)
      .map(point => [point.time, point.value]),
    z: 2,
  }))

  return {
    animation: false,
    // The reset time lives below the plot, so the top no longer reserves a
    // label band; only the y-axis edge needs a little breathing room.
    grid: { left: 40, right: 8, top: 12, bottom: 22 },
    // Reading aid only: keep the full range in the option so every page load
    // starts at the default view. Both axes zoom with the wheel and pan with
    // drag; each axis keeps its own range while live snapshots refresh.
    dataZoom: [
      { type: 'inside', xAxisIndex: 0, filterMode: 'none',
        zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false },
      { type: 'inside', yAxisIndex: 0, filterMode: 'none',
        zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false },
    ],
    tooltip: {
      trigger: 'axis',
      axisPointer: {
        type: 'line',
        label: { formatter: (params: { value: number }) => formatClock(Number(params.value)) },
      },
      valueFormatter: (value: unknown) => formatValue(Number(value), unit),
      // 时间轴没有日期语义，轴气泡和悬浮标题都从原始时间戳统一格式化；
      // 长跨度的时间轴也要走这里，否则会回落到带秒的完整时间戳。
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [params]
        const raw = (list[0] as { value?: unknown } | undefined)?.value
        const moment = Array.isArray(raw) ? raw[0] : raw
        // 读数之间只用空格分隔，不用彩色圆点或中点做分隔符。
        const rows = list
          .filter((item) => (item as { seriesType?: string }).seriesType === 'line')
          .map((item) => {
            const entry = item as { value?: unknown }
            const value = Array.isArray(entry.value) ? entry.value[1] : entry.value
            return value === null || value === undefined ? '' : formatValue(Number(value), unit)
          })
          .filter((row) => row !== '')
        const clock = formatClock(Number(moment))
        return rows.length ? `${clock}&nbsp;&nbsp;&nbsp;${rows.join(' ')}` : clock
      },
    },
    xAxis: {
      // A time axis can only scale through ECharts' nice intervals and would skip
      // some Mondays, so short windows use a linear value axis carrying the raw
      // timestamps with a hand-built tick set instead.
      type: showWeekday ? 'value' : 'time',
      min: start,
      max: end,
      ...(showWeekday ? { axisTick: { customValues: weekdayTicks } } : {}),
      axisLabel: {
        color: '#94a3b8',
        fontSize: 9,
        // A value axis renders the custom grid but drops the values that coincide
        // with the extent, so the range edges are kept through these two flags.
        showMinLabel: true,
        showMaxLabel: true,
        hideOverlap: !showWeekday,
        ...(showWeekday ? { customValues: weekdayTicks } : {}),
        rich: {
          week: { color: '#475569', fontSize: 9, fontWeight: 'bold' },
        },
        formatter: (value: number) => {
          const date = new Date(value)
          const label = `${date.getMonth() + 1}/${date.getDate()}`
          return showWeekday && date.getDay() === 1 ? `{week|${label}周一}` : label
        },
      },
      axisLine: { lineStyle: { color: '#e2e8f0' } },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      min: (extent: { min: number }) => Math.floor(Math.min(0, extent.min)),
      ...(yMax !== undefined ? { max: yMax } : {}),
      axisLabel: {
        color: '#94a3b8',
        fontSize: 9,
        formatter: (value: number) => formatValue(value, unit),
      },
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: '#eef2f7' } },
    },
    series: [
      ...paceSeries,
      ...measuredSeries,
      {
        type: 'line',
        showSymbol: false,
        smooth: false,
        itemStyle: { color: '#22c55e' },
        lineStyle: { color: '#22c55e', width: 2 },
        data: points.map((point) => [point.time, point.value]),
        markLine,
        z: 3,
      },
      {
        type: 'scatter',
        symbolSize: 5,
        itemStyle: { color: '#22c55e' },
        data: dotData,
        silent: true,
        tooltip: { show: false },
        // The measured dot stays visible when the period reference begins within a few pixels.
        z: 6,
      },
      ...paceStartDots,
    ],
  }
}

export type ZoomRange = { start?: number; end?: number }

/** Reapply each axis's current dataZoom window after live snapshots rebuild
 *  the chart option, so refreshes do not reset the user's zoom. */
export function carryZoomRanges(
  option: NonNullable<ReturnType<typeof quotaChartOptions>>,
  current: ZoomRange[] | undefined,
): NonNullable<ReturnType<typeof quotaChartOptions>> {
  if (!current?.length || !option.dataZoom?.length) return option
  return {
    ...option,
    dataZoom: option.dataZoom.map((zoom, index) => {
      const range = current[index]
      return range?.start == null || range.end == null
        ? zoom
        : { ...zoom, start: range.start, end: range.end }
    }),
  }
}
