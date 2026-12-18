import assert from 'node:assert/strict'
import { test } from 'node:test'
import { carryZoomRanges, quotaChartOptions } from './quotaChartOptions.ts'

// 30 天跨度会走时间轴分支，这里正是此前回落到默认格式化（带年份和秒）的场景。
const tooltip = (moment: Date) => {
  const options = quotaChartOptions({
    windowStart: new Date(2026, 2, 1).toISOString(),
    windowEnd: new Date(2026, 3, 1).toISOString(),
    points: [{ at: moment.toISOString(), value: 98 }],
  })!
  const formatter = (options.tooltip as { formatter: (params: unknown) => string }).formatter
  return formatter([{ seriesType: 'line', marker: '<i></i>', value: [moment.getTime(), 98] }])
}

test('悬浮时间在当年省略年份，读数只用空格分隔', () => {
  const year = new Date().getFullYear()
  assert.equal(tooltip(new Date(year, 2, 5, 7, 8, 9)), '3/5 07:08&nbsp;&nbsp;&nbsp;98%')
  assert.equal(tooltip(new Date(year + 1, 0, 3, 7, 8, 9)), `${year + 1}/1/3 07:08&nbsp;&nbsp;&nbsp;98%`)
})

test('short quota axes keep date ticks sparse and allow overlap hiding', () => {
  const start = new Date(2026, 11, 10).getTime()
  const end = new Date(2026, 11, 25).getTime()
  const options = quotaChartOptions({
    windowStart: new Date(start).toISOString(),
    windowEnd: new Date(end).toISOString(),
    points: [{ at: new Date(start).toISOString(), value: 100 }],
  })!
  const xAxis = options.xAxis as {
    axisLabel: { hideOverlap?: boolean; customValues?: number[] }
  }
  assert.equal(xAxis.axisLabel.hideOverlap, true)
  const ticks = xAxis.axisLabel.customValues ?? []
  assert.ok(ticks.length >= 2 && ticks.length <= 4)
  assert.equal(ticks[0], start)
  assert.equal(ticks[ticks.length - 1], end)
  for (let index = 1; index < ticks.length; index += 1) {
    assert.ok(ticks[index]! - ticks[index - 1]! >= 2 * 24 * 60 * 60 * 1000)
  }
})

test('reset time does not draw a full-height dashed marker across date labels', () => {
  const options = quotaChartOptions({
    windowStart: new Date(2026, 11, 10).toISOString(),
    windowEnd: new Date(2026, 11, 25).toISOString(),
    resetAt: new Date(2026, 11, 24).toISOString(),
    points: [{ at: new Date(2026, 11, 11).toISOString(), value: 96 }],
  })!
  const series = options.series as Array<{ markLine?: unknown }>
  assert.equal(series.some(item => item.markLine != null), false)
})

test('both axes zoom independently and refresh keeps each axis range', () => {
  const options = quotaChartOptions({
    windowStart: '2026-12-01T00:00:00+08:00',
    windowEnd: '2026-12-28T00:00:00+08:00',
    max: 100,
    points: [{ at: '2026-12-02T00:00:00+08:00', value: 90 }],
  })!
  const zoom = options.dataZoom as Array<{
    xAxisIndex?: number; yAxisIndex?: number
    zoomOnMouseWheel?: boolean; moveOnMouseMove?: boolean
  }>
  assert.deepEqual(zoom.map(item => item.xAxisIndex ?? item.yAxisIndex), [0, 0])
  assert.deepEqual(zoom.map(item => [item.zoomOnMouseWheel, item.moveOnMouseMove]),
    [[true, true], [true, true]])

  const carried = carryZoomRanges(options, [{ start: 12, end: 48 }, { start: 30, end: 70 }])
  const ranges = carried.dataZoom as Array<{ start?: number; end?: number }>
  assert.deepEqual(ranges.map(item => [item.start, item.end]), [[12, 48], [30, 70]])
})

test('percentage quota axes never extend below zero while dollar balances may', () => {
  const percent = quotaChartOptions({
    windowStart: '2026-12-01T00:00:00+08:00',
    windowEnd: '2026-12-28T00:00:00+08:00',
    unit: '%', max: 100,
    points: [{ at: '2026-12-02T00:00:00+08:00', value: 5 }],
  })!
  const percentAxis = percent.yAxis as { min?: number | ((extent: { min: number }) => number) }
  const percentMin = typeof percentAxis.min === 'function' ? percentAxis.min({ min: -15 }) : percentAxis.min
  assert.equal(percentMin, 0)

  const dollars = quotaChartOptions({
    windowStart: '2026-12-01T00:00:00+08:00',
    windowEnd: '2026-12-28T00:00:00+08:00',
    unit: '$',
    points: [{ at: '2026-12-02T00:00:00+08:00', value: -1.5 }],
  })!
  const dollarAxis = dollars.yAxis as { min?: number | ((extent: { min: number }) => number) }
  const dollarMin = typeof dollarAxis.min === 'function' ? dollarAxis.min({ min: -1.5 }) : dollarAxis.min
  assert.equal(dollarMin, -2)
})
