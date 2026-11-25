import { test } from 'node:test'
import assert from 'node:assert/strict'
import { AXIS_END, AXIS_START, clocks, dateBands } from './clockModel'

test('the zero meridian and London share a label only before daylight saving', () => {
  const winter = clocks(new Date('2026-01-15T04:00:00Z'))
  assert.equal(winter.find(clock => clock.id === 'utc')?.name, '零时区 / 伦敦')
  assert.ok(!winter.some(clock => clock.id === 'london'))
  const summer = clocks(new Date('2026-07-15T04:00:00Z'))
  assert.equal(summer.find(clock => clock.id === 'london')?.time, '05:00')
  assert.equal(summer.find(clock => clock.id === 'beijing')?.time, '12:00')
  assert.equal(summer.find(clock => clock.id === 'new-york')?.time, '00:00')
})

test('date bands meet exactly at midnight and span the full UTC−12 through UTC+14 axis', () => {
  const bands = dateBands(new Date('2026-11-24T23:30:00Z'))
  assert.deepEqual(bands.map(band => band.label), ['昨日 · 11月24日', '今日 · 11月25日'])
  assert.equal(bands[0]?.x, AXIS_START)
  assert.equal(bands[1]?.x, bands[0]!.x + bands[0]!.width)
  assert.equal(bands[1]!.x + bands[1]!.width, AXIS_END)
})
