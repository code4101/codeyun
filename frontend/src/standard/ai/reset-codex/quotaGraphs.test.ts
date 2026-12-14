import assert from 'node:assert/strict'
import test from 'node:test'
import { buildCodexGraph, chartNotes } from './quotaGraphs.ts'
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

test('codex chart keeps the 5-hour resets as their own measured series', () => {
  const graph = buildCodexGraph({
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
  })

  assert.ok(graph)
  assert.equal(graph.series?.length, 1)
  assert.equal(graph.series?.[0]?.label, '5 小时余额')
  assert.deepEqual(graph.series?.[0]?.points.map(point => point.value), [0, 100])
  assert.deepEqual(graph.paces?.map(pace => pace.label).sort(), [
    '5 小时匀速消耗基准', '每周匀速消耗基准',
  ])
  assert.equal(chartNotes(graph).series[0]?.color, '#f59e0b')
})
