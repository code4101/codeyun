import assert from 'node:assert/strict'
import test from 'node:test'
import { opencodeMonthlyChart, opencodePaces } from './opencodePaces.ts'

const MONTH_START = '2026-11-28T00:00:00+08:00'
const MONTH_END = '2026-12-28T00:00:00+08:00'
const WEEK_START = '2026-11-30T00:00:00+08:00'
const WEEK_END = '2026-12-07T00:00:00+08:00'
const ROLL_START = '2026-11-30T08:00:00+08:00'
const ROLL_END = '2026-11-30T13:00:00+08:00'
const NOW = '2026-11-30T10:00:00+08:00'

function history(startAt: string, endAt: string, minutes: number,
  points: { at: string; remaining_percent: number }[]) {
  const last = points[points.length - 1]
  return { name: '', window_start: startAt, window_end: endAt, reset_at: endAt,
    period_minutes: minutes, periods: [{ start_at: startAt, reset_at: endAt }],
    remaining_percent: last?.remaining_percent ?? 100, points }
}

function fixture() {
  return {
    available: true, observed_at: NOW, error: '', monthly_window: null,
    windows: [
      { id: 'rolling', label: '5 小时', remaining_percent: 96, reset_at: ROLL_END, status: 'ok' },
      { id: 'weekly', label: '每周', remaining_percent: 89, reset_at: WEEK_END, status: 'ok' },
      { id: 'monthly', label: '每月', remaining_percent: 98, reset_at: MONTH_END, status: 'ok' },
    ],
    window_histories: {
      monthly: history(MONTH_START, MONTH_END, 43200, [
        { at: '2026-11-28T12:00:00+08:00', remaining_percent: 100 },
        { at: NOW, remaining_percent: 98 },
      ]),
      weekly: history(WEEK_START, WEEK_END, 10080, [
        { at: WEEK_START, remaining_percent: 100 },
        { at: NOW, remaining_percent: 89 },
      ]),
      rolling: history(ROLL_START, ROLL_END, 300, [
        { at: ROLL_START, remaining_percent: 100 },
        { at: NOW, remaining_percent: 96 },
      ]),
    },
  }
}

test('the monthly green line keeps measured points only', () => {
  const chart = opencodeMonthlyChart(fixture())
  assert.ok(chart)
  assert.equal(chart.actualLabel, '实际额度')
  assert.deepEqual((chart.paces ?? []).map(pace => pace.label), [
    '5 小时匀速消耗基准（占月 20%）', '每周匀速消耗基准（占月 50%）', '每月匀速消耗基准（占月 100%）',
  ])
  assert.equal(chart.max, 100)
  assert.deepEqual(chart.points[0], { at: '2026-11-28T12:00:00+08:00', value: 100 })
})

test('the monthly chart never invents a 100% point at the cycle start', () => {
  const measured = fixture()
  measured.window_histories.monthly.points = [{ at: NOW, remaining_percent: 98 }]
  const chart = opencodeMonthlyChart(measured)
  assert.ok(chart)
  assert.deepEqual(chart.points, [{ at: NOW, value: 98 }])
})

test('short-window envelopes start on the monthly line and fall by their share', () => {
  const paces = opencodePaces(fixture())
  const weekly = paces.find(pace => pace.group === 'weekly')
  const rolling = paces.find(pace => pace.group === 'rolling')
  const monthly = paces.find(pace => pace.group === 'monthly')
  assert.ok(weekly && rolling && monthly)
  assert.ok(weekly.startValue > 98 && weekly.startValue <= 100)
  assert.equal(weekly.endValue, Math.round((weekly.startValue - 50) * 100) / 100)
  assert.ok(rolling.startValue > 98 && rolling.startValue < 99)
  assert.equal(rolling.endValue, Math.round((rolling.startValue - 20) * 100) / 100)
  assert.deepEqual([monthly.startValue, monthly.endValue], [100, 0])
  assert.equal(Date.parse(weekly.endAt), Date.parse(WEEK_END))
  assert.equal(Date.parse(rolling.endAt), Date.parse(ROLL_END))
  assert.deepEqual([rolling.showFloor, weekly.showFloor, monthly.showFloor], [true, true, undefined])
  assert.deepEqual([rolling.color, weekly.color, monthly.color], ['#f59e0b', '#3b82f6', '#94a3b8'])
})

test('short-window envelopes floor at zero when the monthly allowance is low', () => {
  const low = fixture()
  low.window_histories.monthly.points = [
    { at: '2026-11-28T12:00:00+08:00', remaining_percent: 100 },
    { at: WEEK_START, remaining_percent: 10 },
  ]
  const paces = opencodePaces(low)
  const weekly = paces.find(pace => pace.group === 'weekly')
  const rolling = paces.find(pace => pace.group === 'rolling')
  assert.equal(weekly?.startValue, 10)
  assert.equal(weekly?.endValue, 0)
  assert.equal(rolling?.startValue, 10)
  assert.equal(rolling?.endValue, 0)
  assert.ok(paces.every(pace => pace.startValue >= 0 && pace.endValue >= 0))
})

test('pace colors follow period order instead of fixed window ids', () => {
  const data = fixture()
  const paces = opencodePaces({
    ...data,
    window_histories: {
      weekly: data.window_histories.weekly,
      monthly: data.window_histories.monthly,
    },
  })

  assert.deepEqual(paces.map(pace => pace.group), ['weekly', 'monthly'])
  assert.deepEqual(paces.map(pace => pace.color), ['#f59e0b', '#94a3b8'])
})
