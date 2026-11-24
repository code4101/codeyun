import assert from 'node:assert/strict'
import test from 'node:test'
import { calendarGroupingLevels, groupingKey, groupingOptions, groupResourceNodes } from '../src/components/resource-explorer/resourceGrouping.ts'
import type { ResourceGroupingLevel, ResourceSortOrder } from '../src/components/resource-explorer/resourceGrouping.ts'

type Video = {id: string; title: string; author: string; published?: number; series?: string[]}
const { year, month } = calendarGroupingLevels((video: Video) => video.published, 'Asia/Shanghai')
const levels: ResourceGroupingLevel<Video>[] = [
  year, month,
  {id: 'author', label: '按作者', buckets: video => [{key: video.author, label: video.author}]},
  {id: 'series', label: '按系列', missingLabel: '未归入系列', buckets: video => (video.series ?? []).map(key => ({key, label: key}))},
]
const videos: Video[] = [
  {id: 'later', title: '后篇', author: '作者甲', published: Date.parse('2026-11-01T00:00:00Z') / 1000, series: ['党史', '自订']},
  {id: 'earlier', title: '前篇', author: '作者甲', published: Date.parse('2026-10-31T16:00:00Z') / 1000},
  {id: 'unknown', title: '无日期', author: '作者乙'},
]
function group(views: Record<string, string>, query = '', scope: string | null = null, orders: Record<string, ResourceSortOrder> = {}, items = videos) {
  return groupResourceNodes(items, {
    scope, levels, viewAt: path => views[groupingKey(scope, path)] ?? 'flat',
    orderAt: path => orders[groupingKey(scope, path)] ?? 'asc', query,
    toNode: video => ({id: video.id, name: video.title, kind: 'file'}),
    matches: (video, query) => video.title.includes(query), isExpanded: () => !!query,
    compare: (first, second, order) => (order === 'desc' ? -1 : 1) * ((first.published ?? 0) - (second.published ?? 0)),
  })
}

test('each virtual branch chooses only its next layer; month needs a known year', () => {
  const authorPath = [['author', '作者甲']] as const
  const yearPath = [...authorPath, ['year', '2026']] as const
  const views = {[groupingKey(null, [])]: 'author', [groupingKey(null, authorPath)]: 'year', [groupingKey(null, yearPath)]: 'month'}
  assert.deepEqual(groupingOptions(levels, []).map(level => level.id), ['year', 'author', 'series'])
  assert.deepEqual(groupingOptions(levels, [['year', '2026'], ['author', '作者甲']]).map(level => level.id), ['month', 'series'])
  assert.equal(groupingOptions(levels, [['year', null]]).some(level => level.id === 'month'), false)
  const [first, second] = group(views)
  const leafFolder = first.children?.[0]?.children?.[0]
  assert.equal(leafFolder?.name, '11 月')
  assert.deepEqual(leafFolder?.children?.map(node => node.resourceId), ['earlier', 'later'])
  assert.equal(second.children?.[0]?.resourceId, 'unknown')
  assert.equal(group(views, '', 'another-folder')[0].id, 'unknown')
  assert.equal(group(views, '前篇')[0].children?.[0]?.children?.[0]?.children?.length, 1)
  assert.equal(group(views, '2026')[0].children?.[0]?.children?.[0]?.children?.length, 2)
})

test('sort direction applies only to direct children and keeps unknown groups last', () => {
  const scope = 'custom-folder'
  const root = groupingKey(scope, [])
  const thisYear = [['year', '2026']] as const
  const yearKey = groupingKey(scope, thisYear)
  const november = groupingKey(scope, [...thisYear, ['month', '11']])
  const views = {[root]: 'year', [yearKey]: 'month'}
  const items = [...videos,
    {id: 'previous', title: '旧年', author: '作者甲', published: Date.parse('2025-12-01T00:00:00Z') / 1000},
    {id: 'october', title: '十月', author: '作者甲', published: Date.parse('2026-10-01T00:00:00Z') / 1000},
  ]
  const ascending = group(views, '', scope, {}, items)
  assert.deepEqual(ascending.map(node => node.name), ['2025 年', '2026 年', '日期未知'])
  const descending = group(views, '', scope, {[root]: 'desc', [november]: 'desc'}, items)
  assert.deepEqual(descending.map(node => node.name), ['2026 年', '2025 年', '日期未知'])
  assert.deepEqual(descending[0].children?.map(node => node.name), ['10 月', '11 月'])
  assert.deepEqual(descending[0].children?.[1].children?.map(node => node.resourceId), ['later', 'earlier'])
  assert.equal(group(views, '后篇', scope, {[root]: 'desc'}, items)[0].children?.[0].name, '11 月')
})

test('series memberships share resource identity, and unclassified items remain visible', () => {
  const views = {[groupingKey(null, [])]: 'series'}
  const nodes = group(views)
  const aliases = nodes.flatMap(node => node.children ?? []).filter(node => node.resourceId === 'later')
  assert.equal(aliases.length, 2)
  assert.notEqual(aliases[0].id, aliases[1].id)
  assert.equal(nodes.at(-1)?.name, '未归入系列')
  assert.equal(nodes.at(-1)?.children?.length, 2)
  assert.equal(group(views, '党史').length, 1)
  assert.equal(group({[groupingKey(null, [])]: 'year'}).at(-1)?.name, '日期未知')
})
