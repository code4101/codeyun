import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  bestRow,
  compareRealms,
  computeResults,
  defaultConfig,
  effectiveSellRate,
  effectiveTargetTier,
  maxStartTier,
  maxTargetTier,
  REALM_BASIN_BASE,
  REALMS,
  realmCeiling,
  type JubaopenEconConfig,
} from './jubaopenEcon.ts'

const rowAt = (config: JubaopenEconConfig, startTier: number) => {
  const row = computeResults(config).find(item => item.startTier === startTier && !item.direct)
  assert.ok(row, `missing start tier ${startTier}`)
  return row
}

test('default 元婴 chain reaches 五品 and 三品 is the best start', () => {
  const config = defaultConfig()
  assert.equal(maxTargetTier(config), 5)
  assert.equal(effectiveTargetTier(config), 5)
  assert.equal(maxStartTier(config), 4)
  const rows = computeResults(config)
  assert.deepEqual(rows.map(row => row.startTier), [1, 2, 3, 4])

  const third = rowAt(config, 3)
  assert.equal(third.baseItems, 4)
  assert.equal(third.merges, 3)
  assert.equal(third.cost, 1440)
  assert.equal(third.craftDays, 40)
  assert.equal(third.cycleMonths, 3)
  assert.equal(third.craftDaysPerMonth.toFixed(1), '13.3')
  assert.equal(third.netPerItem, 4794)
  assert.equal(Math.round(third.netPerMonth), 1598)
  assert.equal(third.netOverBasin, 1298)
  assert.equal(third.bottleneck, 'basin')

  const second = rowAt(config, 2)
  assert.equal(second.cost, 480)
  assert.equal(second.cycleMonths, 7)
  assert.equal(second.craftDaysPerMonth.toFixed(1), '4.6')
  assert.equal(second.netOverBasin, 522)

  const fourth = rowAt(config, 4)
  assert.equal(fourth.craftMonths, 1.6)
  assert.equal(fourth.cycleMonths, 1.6)
  assert.equal(fourth.craftDaysPerMonth, 30)
  assert.equal(fourth.requiredCraftDaysPerMonth, 48)
  assert.equal(Math.round(fourth.netPerMonth), 146)
  assert.equal(fourth.netOverBasin, -41.25)
  assert.equal(fourth.bottleneck, 'craft')

  assert.equal(bestRow(rows)?.startTier, 3)
})

test('mixed feed uses three main pieces and the rest filler', () => {
  const config = { ...defaultConfig(), materialMode: 'mixed' as const }
  const third = rowAt(config, 3)
  assert.equal(third.cost, 4 * (3 * 60 + 3 * 30))
  assert.equal(Math.round(third.netPerMonth), 1718)
  assert.equal(third.netOverBasin, 1418)
})

test('buying base items uses no crafting time and prices the whole batch', () => {
  const config = { ...defaultConfig(), source: 'buy' as const }
  const fourth = rowAt(config, 4)
  assert.equal(fourth.cost, 2 * 2494)
  assert.equal(fourth.cycleMonths, 1)
  assert.equal(fourth.craftDaysPerMonth, 0)
  assert.equal(Math.round(fourth.netPerMonth), 1246)
  assert.equal(fourth.netOverBasin, 946)
  const third = rowAt(config, 3)
  assert.equal(third.cost, 4 * 499)
  assert.equal(Math.round(third.netOverBasin), 1113)
  assert.equal(bestRow(computeResults(config))?.startTier, 3)
})

test('金丹 caps the target at 四品; its stone baseline changes the ranking value', () => {
  const config = { ...defaultConfig(), realm: 'jindan' as const, craftCap: 3, basinBase: 200 }
  assert.equal(maxTargetTier(config), 4)
  assert.equal(effectiveTargetTier(config), 4)
  const rows = computeResults(config)
  assert.deepEqual(rows.map(row => row.startTier), [1, 2, 3])
  const third = rowAt(config, 3)
  assert.equal(third.baseItems, 2)
  assert.equal(third.cost, 720)
  assert.equal(third.cycleMonths, 1)
  assert.equal(third.craftDaysPerMonth, 20)
  assert.equal(Math.round(third.netPerMonth), 527)
  assert.equal(third.netOverBasin, 327)
  assert.equal(bestRow(rows)?.startTier, 3)
})

test('sell rate stacks difficulty and appraisal', () => {
  const config = defaultConfig()
  assert.equal(effectiveSellRate(config), 0.5)
  assert.equal(effectiveSellRate({ ...config, appraised: false }), 0.25)
  assert.equal(effectiveSellRate({ ...config, difficulty: 'casual' }), 0.9)
})

test('a craft longer than the monthly production window is marked infeasible', () => {
  const config = { ...defaultConfig(), realm: 'huashen' as const, craftCap: 5 }
  const direct = computeResults(config).find(row => row.direct)
  assert.ok(direct)
  assert.equal(direct.startTier, 5)
  assert.equal(direct.feasible, false)
  assert.equal(bestRow(computeResults(config))?.feasible, true)
})

test('basin stone baseline follows realm and tops out at 500', () => {
  assert.equal(REALM_BASIN_BASE.fan, 70)
  assert.equal(REALM_BASIN_BASE.lianqi, 70)
  assert.equal(REALM_BASIN_BASE.zhuji, 120)
  assert.equal(REALM_BASIN_BASE.jindan, 200)
  assert.equal(REALM_BASIN_BASE.yuanying, 300)
  assert.equal(REALM_BASIN_BASE.huashen, 500)
  assert.equal(REALM_BASIN_BASE.lianxu, 500)
})

test('more basins split merge months and the monthly crafting time', () => {
  const config = { ...defaultConfig(), basinCount: 3 }
  const first = rowAt(config, 1)
  assert.equal(first.merges, 15)
  assert.equal(first.craftMonths.toFixed(1), '1.1')
  assert.equal(first.mergeMonths, 5)
  assert.equal(first.cycleMonths, 5)
  assert.equal(first.craftDaysPerMonth, 6.4)
  assert.equal(first.netOverBasin, 289.2)
})

test('realm ceiling unlocks one tier per realm and stops at five', () => {
  const find = (id: string) => {
    const realm = REALMS.find(item => item.id === id)
    assert.ok(realm)
    return realm
  }
  assert.deepEqual(realmCeiling(find('fan')), { feedCap: 0, input: 0, output: 0 })
  assert.deepEqual(realmCeiling(find('lianqi')), { feedCap: 1, input: 1, output: 2 })
  assert.deepEqual(realmCeiling(find('zhuji')), { feedCap: 2, input: 2, output: 3 })
  assert.deepEqual(realmCeiling(find('jindan')), { feedCap: 3, input: 3, output: 4 })
  assert.deepEqual(realmCeiling(find('yuanying')), { feedCap: 4, input: 4, output: 5 })
  assert.deepEqual(realmCeiling(find('huashen')), { feedCap: 5, input: 4, output: 5 })
})

test('realm comparison shows the five-tier switch at 元婴', () => {
  const rows = compareRealms(defaultConfig())
  const at = (id: string) => {
    const row = rows.find(item => item.realm.id === id)
    assert.ok(row?.best, `missing best for ${id}`)
    return row.best
  }

  assert.equal(at('lianqi').startTier, 1)
  assert.equal(at('lianqi').targetTier, 2)
  assert.equal(at('lianqi').netOverBasin, -56)

  assert.equal(at('zhuji').startTier, 2)
  assert.equal(at('zhuji').targetTier, 3)
  assert.equal(at('zhuji').netOverBasin, 9.5)

  assert.equal(at('jindan').startTier, 3)
  assert.equal(at('jindan').targetTier, 4)
  assert.equal(at('jindan').netOverBasin, 327)

  assert.equal(at('yuanying').startTier, 3)
  assert.equal(at('yuanying').targetTier, 5)
  assert.equal(at('yuanying').netOverBasin, 1298)

  assert.equal(at('huashen').startTier, 3)
  assert.equal(at('huashen').targetTier, 5)
  assert.equal(at('huashen').netOverBasin, 1098)
})
