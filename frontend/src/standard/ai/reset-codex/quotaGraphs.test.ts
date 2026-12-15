import assert from 'node:assert/strict'
import test from 'node:test'
import {
  buildCodexGraph, chartNotes, defaultCodexWindowKey, resolveCodexWindowKey, windowPaceColor,
} from './quotaGraphs.ts'
import type { CodexQuotaWindowHistory } from '../../../lib/lingnet/quota/types.ts'

const WEEK_START = '2026-12-12T13:00:00+08:00'
const WEEK_END = '2026-12-19T12:03:00+08:00'
const FIVE_START = '2026-12-14T09:00:00+08:00'
const FIVE_END = '2026-12-14T14:00:00+08:00'

function history(
  startAt: string,
  endAt: string,
  minutes: number,
  points: { at: string; remaining_percent: number }[],
): CodexQuotaWindowHistory {
  return {
    name: '通用使用限额', window_start: startAt, window_end: endAt,
    reset_at: endAt, period_minutes: minutes,
    periods: [{ start_at: startAt, reset_at: endAt }],
    remaining_percent: points[points.length - 1]?.remaining_percent ?? 100,
    points,
  }
}

function fixture() {
  return {
    general_window: history(WEEK_START, WEEK_END, 10080, [
      { at: WEEK_START, remaining_percent: 100 },
      { at: '2026-12-14T09:00:00+08:00', remaining_percent: 21 },
    ]),
    window_histories: {
      'codex:10080': history(WEEK_START, WEEK_END, 10080, [
        { at: WEEK_START, remaining_percent: 100 },
        { at: '2026-12-14T09:00:00+08:00', remaining_percent: 21 },
      ]),
      'codex:300': history(FIVE_START, FIVE_END, 300, [
        { at: '2026-12-13T19:00:00+08:00', remaining_percent: 0 },
        { at: '2026-12-14T09:00:00+08:00', remaining_percent: 100 },
      ]),
    },
  }
}

test('codex chart plots the long window by default without mixing shorter-window scales', () => {
  const graph = buildCodexGraph(fixture())

  assert.ok(graph)
  assert.equal(graph.actualLabel, '每周余额')
  assert.equal(graph.series, undefined)
  assert.deepEqual(graph.points.map(point => point.value), [100, 21])
  assert.deepEqual(graph.paces?.map(pace => pace.label), ['每周匀速消耗基准'])
  assert.equal(graph.paces?.[0]?.color, '#94a3b8')
  assert.equal(graph.paces?.[0]?.group, 'codex:10080')
  assert.deepEqual(chartNotes(graph).series, [])
})

test('selecting the five-hour window keeps its own measured axis and pace', () => {
  const graph = buildCodexGraph(fixture(), 'codex:300')

  assert.ok(graph)
  assert.equal(graph.actualLabel, '5 小时余额')
  assert.equal(graph.series, undefined)
  assert.deepEqual(graph.points.map(point => point.value), [0, 100])
  assert.deepEqual(graph.paces?.map(pace => pace.label), ['5 小时匀速消耗基准'])
  assert.equal(graph.paces?.[0]?.color, '#f59e0b')
  assert.equal(graph.paces?.[0]?.group, 'codex:300')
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
  assert.equal(windowPaceColor('5 小时', chartNotes(fiveHour)), '#f59e0b')
})
