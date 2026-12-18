import assert from 'node:assert/strict'
import { test } from 'node:test'
import { assignPaceColors, buildPaceSegmentItems, buildPaceSegments } from './chartPaces.ts'
import { quotaChartOptions } from './quotaChartOptions.ts'
import { buildOpenAiGraph } from './quotaGraphs.ts'

const day = (n: number) => `2026-09-${String(n).padStart(2, '0')}T00:00:00Z`
const pace = (start: number, end: number) => ({
  startAt: day(start), endAt: day(end), startValue: 100, endValue: 0, label: '',
})

test('measured start dots draw above close reference dots at their real value and time', () => {
  const measuredAt = '2026-09-20T00:27:00Z'
  const options = quotaChartOptions({
    windowStart: day(19), windowEnd: day(27), resetAt: day(27), max: 100,
    points: [{ at: measuredAt, value: 99 }], paces: [pace(20, 27)],
  })!
  const markers = options.series.filter(series => series.type === 'scatter') as Array<{
    itemStyle?: { color?: string }; data: unknown; z?: number
  }>
  const measured = markers.find(series => series.itemStyle?.color === '#22c55e')
  const reference = markers.find(series => series.itemStyle?.color === '#94a3b8')
  assert.deepEqual(measured?.data, [[Date.parse(measuredAt), 99]])
  assert.deepEqual(reference?.data, [[Date.parse(day(20)), 100]])
  assert.ok(Number(measured?.z) > Number(reference?.z))
  const series = options.series as Array<{
    type?: string; silent?: boolean; lineStyle?: { type?: string }
  }>
  assert.ok(series.some(item => item.type === 'line'
    && item.silent === true
    && item.lineStyle?.type === 'dashed'))
})

test('a near-vertical reference keeps its anchor dot without a dashed line', () => {
  const start = Date.parse('2026-09-02T03:00:00Z')
  const end = Date.parse('2026-09-02T08:00:00Z')
  const options = quotaChartOptions({
    windowStart: day(1), windowEnd: day(16), max: 100,
    points: [{ at: new Date(start).toISOString(), value: 90 }],
    paces: [{
      startAt: new Date(start).toISOString(), endAt: new Date(end).toISOString(),
      startValue: 90, endValue: 78, label: '5 小时', color: '#f59e0b',
    }],
  })!
  const series = options.series as Array<{
    type?: string; silent?: boolean; itemStyle?: { color?: string }; data?: unknown
  }>
  assert.equal(series.some(item => item.type === 'line' && item.silent === true), false)
  const anchor = series.find(item =>
    item.type === 'scatter' && item.itemStyle?.color === '#f59e0b')
  assert.deepEqual(anchor?.data, [[start, 90]])
})

test('a short partial reference keeps its dashed envelope and cycle floor', () => {
  const start = Date.parse('2026-09-02T03:00:00Z')
  const end = Date.parse('2026-09-02T08:00:00Z')
  const options = quotaChartOptions({
    windowStart: day(1), windowEnd: day(16), max: 100,
    points: [{ at: new Date(start).toISOString(), value: 90 }],
    paces: [{
      startAt: new Date(start).toISOString(), endAt: new Date(end).toISOString(),
      startValue: 90, endValue: 78, label: '5 小时', color: '#f59e0b', showFloor: true,
    }],
  })!
  const series = options.series as Array<{
    type?: string; silent?: boolean; lineStyle?: { color?: string; type?: string }
    data?: Array<[number, number]>
  }>
  const dashed = series.filter(item => item.type === 'line' && item.silent === true
    && item.lineStyle?.type === 'dashed' && item.lineStyle?.color === '#f59e0b')
  assert.deepEqual(dashed.map(item => item.data), [[[start, 90], [end, 78]]])
  const floors = series.filter(item => item.type === 'line' && item.silent === true
    && item.lineStyle?.type !== 'dashed' && item.lineStyle?.color === '#f59e0b')
  assert.deepEqual(floors.map(item => item.data), [[[start, 78], [end, 78]]])
})

test('the first point after a reset gap and the latest reading are both marked', () => {
  const at = (hour: number) => new Date(2026, 8, 20, hour).toISOString()
  const options = quotaChartOptions({
    windowStart: day(19), windowEnd: day(27), max: 100,
    points: [
      { at: at(10), value: 7 }, { at: at(11), value: 4 }, { at: at(12), value: null },
      { at: at(13), value: 99 }, { at: at(14), value: 98 },
    ],
  })!
  assert.deepEqual(options.series.find(series => series.type === 'scatter')?.data, [
    [Date.parse(at(10)), 7], [Date.parse(at(13)), 99], [Date.parse(at(14)), 98],
  ])
})

test('quota charts zoom both axes within the current view without storing a range', () => {
  const options = quotaChartOptions({
    windowStart: day(19), windowEnd: day(27), max: 100,
    points: [{ at: day(20), value: 90 }],
  })!
  assert.deepEqual(options.dataZoom, [
    { type: 'inside', xAxisIndex: 0, filterMode: 'none',
      zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false },
    { type: 'inside', yAxisIndex: 0, filterMode: 'none',
      zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false },
  ])
})

test('an API account without an allowance has no monthly pace or reset', () => {
  const chart = buildOpenAiGraph({
    configured: true, available: true, monthly_allowance: 0,
    window_start: '2026-11-08T18:25:00+08:00', window_end: '2026-12-10T18:05:00+08:00',
    balance: -1.74, grant_amount: null, grant_start: '', observed_at: '2026-12-10T18:05:00+08:00',
    points: [{ at: '2026-11-08T18:25:00+08:00', value: 10 }, { at: '2026-12-10T18:05:00+08:00', value: -1.74 }],
    error: '',
  })
  assert.equal(chart?.resetAt, undefined)
  assert.deepEqual(chart?.paces, [])
  assert.equal(chart?.max, 10)
})

test('early reset clips the old reference without changing its slope or source', () => {
  const original = pace(20, 27)
  const result = buildPaceSegments([pace(22, 29), original])
  assert.equal(result.length, 2)
  assert.equal(result[0]![1]![0], Date.parse(day(22)))
  assert.ok(Math.abs(result[0]![1]![1] - 100 * 5 / 7) < 1e-10)
  assert.deepEqual(result[1], [[Date.parse(day(22)), 100], [Date.parse(day(29)), 0]])
  assert.equal(original.endAt, day(27))
})

test('normal and delayed resets retain the full old reference', () => {
  for (const start of [27, 28]) {
    assert.deepEqual(buildPaceSegments([pace(20, 27), pace(start, 30)])[0], [
      [Date.parse(day(20)), 100], [Date.parse(day(27)), 0],
    ])
  }
})

test('each successive early reset truncates only its preceding segment', () => {
  const result = buildPaceSegments([pace(20, 27), pace(21, 28), pace(22, 29)])
  assert.deepEqual(result.map(segment => segment[1]![0]), [21, 22, 29].map(n => Date.parse(day(n))))
  assert.ok(result.slice(0, 2).every(segment => Math.abs(segment[1]![1] - 100 * 6 / 7) < 1e-10))
})

test('parallel window references retain their own endpoints and styles', () => {
  const items = buildPaceSegmentItems([
    { ...pace(10, 30), group: 'monthly', label: '每月', color: '#7c3aed' },
    { ...pace(20, 27), group: 'weekly', label: '每周', color: '#d97706' },
    { ...pace(26, 28), group: 'rolling', label: '5 小时', color: '#64748b' },
  ])
  assert.deepEqual(items.map(item => item.data[1]![0]), [30, 27, 28].map(n => Date.parse(day(n))))
  assert.deepEqual(items.map(item => item.pace.color), ['#7c3aed', '#d97706', '#64748b'])
  assert.deepEqual(buildPaceSegments(items.map(item => item.pace)), items.map(item => item.data))
})

test('a partial reference exposes its horizontal cycle floor', () => {
  const start = Date.parse(day(20))
  const end = Date.parse(day(27))
  const options = quotaChartOptions({
    windowStart: day(19), windowEnd: day(27), max: 100,
    points: [{ at: day(25), value: 80 }],
    paces: [{ ...pace(20, 27), startValue: 100, endValue: 60, color: '#3b82f6', showFloor: true }],
  })!
  const series = options.series as Array<{
    type?: string; silent?: boolean; data?: Array<[number, number]>
  }>
  const floors = series.filter(item => item.type === 'line'
    && item.silent === true
    && Array.isArray(item.data)
    && item.data.length === 2
    && item.data[0]![1] === item.data[1]![1])
  assert.deepEqual(floors.map(item => item.data), [[[start, 60], [end, 60]]])
})

test('a clipped whole-window reference does not create a false floor', () => {
  const options = quotaChartOptions({
    windowStart: day(19), windowEnd: day(30), max: 100,
    points: [{ at: day(25), value: 80 }],
    paces: [pace(20, 27), pace(25, 30)],
  })!
  const series = options.series as Array<{
    type?: string; silent?: boolean; data?: Array<[number, number]>
  }>
  const floors = series.filter(item => item.type === 'line'
    && item.silent === true
    && Array.isArray(item.data)
    && item.data.length === 2
    && item.data[0]![1] === item.data[1]![1])
  assert.deepEqual(floors, [])
})

test('pace colors come from reset-cycle order and the longest cycle is gray', () => {
  const three = assignPaceColors([
    { key: 'monthly', minutes: 43200 },
    { key: 'rolling', minutes: 300 },
    { key: 'weekly', minutes: 10080 },
  ])
  assert.deepEqual([three.get('rolling'), three.get('weekly'), three.get('monthly')],
    ['#f59e0b', '#3b82f6', '#94a3b8'])

  const two = assignPaceColors([
    { key: 'long', minutes: 10080 },
    { key: 'short', minutes: 300 },
  ])
  assert.deepEqual([two.get('short'), two.get('long')], ['#f59e0b', '#94a3b8'])

  const one = assignPaceColors([{ key: 'only', minutes: 10080 }])
  assert.equal(one.get('only'), '#94a3b8')
})
