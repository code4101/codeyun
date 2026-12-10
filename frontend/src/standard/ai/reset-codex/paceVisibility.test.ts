import assert from 'node:assert/strict'
import test from 'node:test'
import type { LineChartData } from './chartTypes.ts'
import { hiddenWindowLabels, togglePaceVisibility, withoutHiddenWindowPaces } from './paceVisibility.ts'

const graph: LineChartData = {
  points: [{ at: '2026-12-01T00:00:00+08:00', value: 90 }],
  windowStart: '2026-12-01T00:00:00+08:00',
  windowEnd: '2026-12-28T00:00:00+08:00',
  paces: [
    { startAt: '2026-12-01T08:00:00+08:00', endAt: '2026-12-01T13:00:00+08:00',
      startValue: 90, endValue: 70, label: '5 小时匀速消耗基准（占月 20%）', group: 'rolling', showFloor: true },
    { startAt: '2026-12-01T00:00:00+08:00', endAt: '2026-12-08T00:00:00+08:00',
      startValue: 90, endValue: 40, label: '每周匀速消耗基准（占月 50%）', group: 'weekly', showFloor: true },
    { startAt: '2026-12-01T00:00:00+08:00', endAt: '2026-12-28T00:00:00+08:00',
      startValue: 100, endValue: 0, label: '每月匀速消耗基准（占月 100%）', group: 'monthly' },
  ],
}

test('hiding a local window removes only its dashed reference and floor', () => {
  let hidden = new Set<string>()
  hidden = togglePaceVisibility(hidden, 'opencode', '5 小时')
  assert.deepEqual([...hiddenWindowLabels(hidden, 'opencode')], ['5 小时'])

  const filtered = withoutHiddenWindowPaces(graph, hiddenWindowLabels(hidden, 'opencode'))
  assert.deepEqual(filtered?.paces?.map(pace => pace.group), ['weekly', 'monthly'])

  hidden = togglePaceVisibility(hidden, 'opencode', '5 小时')
  assert.equal(withoutHiddenWindowPaces(graph, hiddenWindowLabels(hidden, 'opencode')), graph)
})

test('equal labels on different cards keep independent visibility', () => {
  const hidden = togglePaceVisibility(new Set<string>(), 'opencode', '每周')
  assert.deepEqual([...hiddenWindowLabels(hidden, 'opencode')], ['每周'])
  assert.deepEqual([...hiddenWindowLabels(hidden, 'another-card')], [])
})
