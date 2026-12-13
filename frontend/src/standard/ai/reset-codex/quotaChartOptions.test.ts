import assert from 'node:assert/strict'
import { test } from 'node:test'
import { quotaChartOptions } from './quotaChartOptions.ts'

// 30 天跨度会走时间轴分支，这里正是此前回落到默认格式化（带年份和秒）的场景。
const tooltipHeader = (moment: Date) => {
  const options = quotaChartOptions({
    windowStart: new Date(2026, 2, 1).toISOString(),
    windowEnd: new Date(2026, 3, 1).toISOString(),
    points: [{ at: moment.toISOString(), value: 98 }],
  })!
  const formatter = (options.tooltip as { formatter: (params: unknown) => string }).formatter
  return formatter([{ seriesType: 'line', marker: '●', value: [moment.getTime(), 98] }]).split('<br/>')[0]
}

test('悬浮时间在当年省略年份，跨年时才补上', () => {
  const year = new Date().getFullYear()
  assert.equal(tooltipHeader(new Date(year, 2, 5, 7, 8, 9)), '3/5 07:08')
  assert.equal(tooltipHeader(new Date(year + 1, 0, 3, 7, 8, 9)), `${year + 1}/1/3 07:08`)
})
