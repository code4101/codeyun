import assert from 'node:assert/strict'
import test from 'node:test'
import {
  codexFiveHourPaces, DEFAULT_CODEX_FIVE_HOUR_SHARE, estimateCodexFiveHourShare,
} from './codexPaces.ts'
import type { CodexQuotaPoint, CodexQuotaWindowHistory } from '../../../lib/lingnet/quota/types.ts'

function history(
  minutes: number,
  points: CodexQuotaPoint[],
  periods: { start_at: string; reset_at: string }[],
): CodexQuotaWindowHistory {
  return {
    name: '', window_start: periods[0]?.start_at ?? '', window_end: periods[periods.length - 1]?.reset_at ?? '',
    reset_at: periods[periods.length - 1]?.reset_at ?? '', period_minutes: minutes,
    periods, remaining_percent: points[points.length - 1]?.remaining_percent ?? 100, points,
  }
}

test('estimates the five-hour share from same-cycle percentage drops and rounds it', () => {
  const fiveHour = history(300, [
    { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T04:59:00+08:00', remaining_percent: 50 },
    { at: '2026-12-10T05:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T09:59:00+08:00', remaining_percent: 22 },
    { at: '2026-12-10T10:00:00+08:00', remaining_percent: 100 },
  ], [
    { start_at: '2026-12-10T00:00:00+08:00', reset_at: '2026-12-10T05:00:00+08:00' },
    { start_at: '2026-12-10T05:00:00+08:00', reset_at: '2026-12-10T10:00:00+08:00' },
  ])
  const weekly = history(10080, [
    { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T04:59:00+08:00', remaining_percent: 93 },
    { at: '2026-12-10T05:00:00+08:00', remaining_percent: 93 },
    { at: '2026-12-10T09:59:00+08:00', remaining_percent: 82 },
  ], [
    { start_at: '2026-12-10T00:00:00+08:00', reset_at: '2026-12-10T10:00:00+08:00' },
  ])

  // Cycle shares are 7/50 = 14% and 11/78 ≈ 14.1%; their median rounds to 14%.
  assert.equal(estimateCodexFiveHourShare(fiveHour, weekly), 14)
})

test('ignores cycles with a reset break or too little usage', () => {
  const fiveHour = history(300, [
    { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T04:59:00+08:00', remaining_percent: 50 },
    { at: '2026-12-10T05:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T07:00:00+08:00', remaining_percent: null },
    { at: '2026-12-10T07:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T09:59:00+08:00', remaining_percent: 20 },
  ], [
    { start_at: '2026-12-10T00:00:00+08:00', reset_at: '2026-12-10T05:00:00+08:00' },
    { start_at: '2026-12-10T05:00:00+08:00', reset_at: '2026-12-10T10:00:00+08:00' },
  ])
  const weekly = history(10080, [
    { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T04:59:00+08:00', remaining_percent: 90 },
    { at: '2026-12-10T05:00:00+08:00', remaining_percent: 90 },
    { at: '2026-12-10T09:59:00+08:00', remaining_percent: 50 },
  ], [
    { start_at: '2026-12-10T00:00:00+08:00', reset_at: '2026-12-10T10:00:00+08:00' },
  ])

  assert.equal(estimateCodexFiveHourShare(fiveHour, weekly), 20)
})

test('falls back to a whole-number estimate when history cannot produce samples', () => {
  assert.equal(estimateCodexFiveHourShare(null, null), DEFAULT_CODEX_FIVE_HOUR_SHARE)

  const empty = history(300, [{ at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 }], [
    { start_at: '2026-12-10T00:00:00+08:00', reset_at: '2026-12-10T05:00:00+08:00' },
  ])
  assert.equal(estimateCodexFiveHourShare(empty, empty), DEFAULT_CODEX_FIVE_HOUR_SHARE)
})

test('projects the current five-hour cycle from the latest measured reference value', () => {
  const fiveHour = history(300, [
    { at: '2026-12-10T10:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T11:00:00+08:00', remaining_percent: 100 },
  ], [
    { start_at: '2026-12-10T10:00:00+08:00', reset_at: '2026-12-10T15:00:00+08:00' },
  ])
  const weekly = history(10080, [
    { at: '2026-12-10T00:00:00+08:00', remaining_percent: 100 },
    { at: '2026-12-10T05:00:00+08:00', remaining_percent: 0 },
    { at: '2026-12-10T05:00:00+08:00', remaining_percent: null },
    { at: '2026-12-10T10:00:00+08:00', remaining_percent: 10 },
    { at: '2026-12-10T11:00:00+08:00', remaining_percent: 10 },
  ], [
    { start_at: '2026-12-10T00:00:00+08:00', reset_at: '2026-12-10T05:00:00+08:00' },
    { start_at: '2026-12-10T05:00:00+08:00', reset_at: '2026-12-10T12:00:00+08:00' },
  ])

  const paces = codexFiveHourPaces({
    fiveHour,
    reference: weekly,
    sharePercent: 14,
    label: '5 小时',
    referenceLabel: '每周',
    group: 'codex:300',
    color: '#f59e0b',
  })

  assert.deepEqual(paces, [{
    startAt: '2026-12-10T10:00:00+08:00',
    endAt: '2026-12-10T15:00:00+08:00',
    startValue: 10,
    endValue: 0,
    label: '5 小时匀速消耗基准（约占每周 14%）',
    group: 'codex:300',
    color: '#f59e0b',
    showFloor: true,
  }])
})
