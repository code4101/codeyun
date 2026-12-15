import assert from 'node:assert/strict'
import test from 'node:test'
import {
  buildCodexGraph, chartNotes, defaultCodexWindowKey, resolveCodexWindowKey, windowPaceColor,
} from './quotaGraphs.ts'
import type { CodexQuotaPoint, CodexQuotaPeriod, CodexQuotaWindowHistory } from '../../../lib/lingnet/quota/types.ts'

const WEEK_START = '2026-12-10T00:00:00+08:00'
const WEEK_END = '2026-12-17T00:00:00+08:00'
const FIVE_START = '2026-12-10T10:00:00+08:00'
const FIVE_END = '2026-12-10T15:00:00+08:00'

function history(
  startAt: string,
  endAt: string,
  minutes: number,
  points: CodexQuotaPoint[],
  periods: CodexQuotaPeriod[],
): CodexQuotaWindowHistory {
  return {
    name: '通用使用限额', window_start: startAt, window_end: endAt,
    reset_at: endAt, period_minutes: minutes, periods,
    remaining_percent: points[points.length - 1]?.remaining_percent ?? 100,
    points,
  }
}

function fixture() {
  const fivePeriods = [
    { start_at: '2026-12-10T00:00:00+08:00', reset_at: '2026-12-10T05:00:00+08:00' },
    { start_at: '2026-12-10T05:00:00+08:00', reset_at: '2026-12-10T10:00:00+08:00' },
    { start_at: FIVE_START, reset_at: FIVE_END },
  ]
  return {
    general_window: history(WEEK_START, WEEK_END, 10080, [
      { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
      { at: '2026-12-10T04:59:00+08:00', remaining_percent: 93 },
      { at: '2026-12-10T05:00:00+08:00', remaining_percent: 93 },
      { at: '2026-12-10T09:59:00+08:00', remaining_percent: 86 },
      { at: '2026-12-10T10:00:00+08:00', remaining_percent: 86 },
      { at: '2026-12-10T11:00:00+08:00', remaining_percent: 86 },
    ], [{ start_at: WEEK_START, reset_at: WEEK_END }]),
    window_histories: {
      'codex:10080': history(WEEK_START, WEEK_END, 10080, [
        { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
        { at: '2026-12-10T04:59:00+08:00', remaining_percent: 93 },
        { at: '2026-12-10T05:00:00+08:00', remaining_percent: 93 },
        { at: '2026-12-10T09:59:00+08:00', remaining_percent: 86 },
        { at: '2026-12-10T10:00:00+08:00', remaining_percent: 86 },
        { at: '2026-12-10T11:00:00+08:00', remaining_percent: 86 },
      ], [{ start_at: WEEK_START, reset_at: WEEK_END }]),
      'codex:300': history('2026-12-10T00:00:00+08:00', '2026-12-11T00:00:00+08:00', 300, [
        { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
        { at: '2026-12-10T04:59:00+08:00', remaining_percent: 50 },
        { at: '2026-12-10T05:00:00+08:00', remaining_percent: 100 },
        { at: '2026-12-10T09:59:00+08:00', remaining_percent: 50 },
        { at: '2026-12-10T10:00:00+08:00', remaining_percent: 100 },
        { at: '2026-12-10T11:00:00+08:00', remaining_percent: 100 },
      ], fivePeriods),
    },
  }
}

test('codex weekly chart projects the estimated five-hour reference in yellow', () => {
  const graph = buildCodexGraph(fixture())

  assert.ok(graph)
  assert.equal(graph.actualLabel, '每周余额')
  assert.equal(graph.series, undefined)
  assert.deepEqual(graph.points.map(point => point.value), [100, 93, 93, 86, 86, 86])
  const fiveHour = graph.paces?.find(pace => pace.group === 'codex:300')
  const weekly = graph.paces?.find(pace => pace.group === 'codex:10080')
  assert.ok(fiveHour && weekly)
  assert.equal(fiveHour.label, '5 小时匀速消耗基准（约占每周 14%）')
  assert.equal(fiveHour.color, '#f59e0b')
  assert.deepEqual([fiveHour.startValue, fiveHour.endValue], [86, 72])
  assert.equal(fiveHour.showFloor, true)
  assert.equal(Date.parse(fiveHour.startAt), Date.parse(FIVE_START))
  assert.equal(weekly.color, '#94a3b8')
  assert.deepEqual([weekly.startValue, weekly.endValue], [100, 0])
  assert.deepEqual(chartNotes(graph).series, [])
})

test('selecting the five-hour window keeps its own measured axis and pace', () => {
  const graph = buildCodexGraph(fixture(), 'codex:300')

  assert.ok(graph)
  assert.equal(graph.actualLabel, '5 小时余额')
  assert.equal(graph.series, undefined)
  assert.deepEqual(graph.points.map(point => point.value), [100, 50, 100, 50, 100, 100])
  assert.equal(graph.paces?.length, 3)
  assert.ok(graph.paces?.every(pace => pace.label === '5 小时匀速消耗基准'))
  assert.ok(graph.paces?.every(pace => pace.color === '#f59e0b'))
  assert.ok(graph.paces?.every(pace => pace.group === 'codex:300'))
})

test('codex window resolution defaults to weekly and falls back from stale keys', () => {
  const data = fixture()
  assert.equal(defaultCodexWindowKey(data), 'codex:10080')
  assert.equal(resolveCodexWindowKey(data, 'codex:300'), 'codex:300')
  assert.equal(resolveCodexWindowKey(data, 'missing:1'), 'codex:10080')
})

test('window labels use reference colors and never the green actual line', () => {
  const weekly = buildCodexGraph(fixture())
  const fiveHour = buildCodexGraph(fixture(), 'codex:300')
  assert.ok(weekly && fiveHour)

  assert.equal(windowPaceColor('每周', chartNotes(weekly)), '#94a3b8')
  assert.equal(windowPaceColor('5 小时', chartNotes(weekly)), '#f59e0b')
  assert.equal(windowPaceColor('5 小时', chartNotes(fiveHour)), '#f59e0b')
})
