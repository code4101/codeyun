import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  buildItems, dropRow, groupOrderLabel, groupSequence, inputWidth, newGroupName, selectWidth, textWidth,
} from './layout.ts'

const rows = [
  { id: 'a', group: '甲' },
  { id: 'b', group: '甲' },
  { id: 'c', group: '' },
  { id: 'd', group: '乙' },
]

test('group numbering uses Excel columns across letter boundaries', () => {
  assert.deepEqual([0, 1, 25, 26, 27, 51, 52, 701, 702].map(groupOrderLabel),
    ['A', 'B', 'Z', 'AA', 'AB', 'AZ', 'BA', 'ZZ', 'AAA'])
})

test('saved order first, empty new groups kept, ungrouped last', () => {
  assert.deepEqual(groupSequence(rows, ['乙', '空组']), ['乙', '空组', '甲', ''])
})

test('items: headers with counts, empty group header, collapsed group hides rows', () => {
  const items = buildItems(rows, ['甲', '空组'], new Set(['乙']))
  assert.deepEqual(items.map((i) => (i.header ? `#${i.group}(${i.count})` : i.id)),
    ['#甲(2)', 'a', 'b', '#空组(0)', '#乙(1)', '#(1)', 'c'])
})

test('ungrouped header hidden when nothing is ungrouped', () => {
  const items = buildItems([{ id: 'a', group: '甲' }], [], new Set())
  assert.deepEqual(items.map((i) => i.id), ['group:甲', 'a'])
})

test('dropping a row below another group header moves it into that group', () => {
  const order = ['甲', '空组', '乙']
  const items = buildItems(rows, order, new Set())
  // ['#甲','a','b','#空组','#乙','d','#','c']：把 c(7) 拖到 #空组 之后(4)
  const result = dropRow(items, rows, order, new Set(), 7, 4)
  assert.equal(result?.group, '空组')
  assert.deepEqual(result?.order.map((r) => `${r.id}:${r.group}`), ['a:甲', 'b:甲', 'c:空组', 'd:乙'])
})

test('reorder within a group keeps the group', () => {
  const items = buildItems(rows, ['甲', '乙'], new Set())
  const result = dropRow(items, rows, ['甲', '乙'], new Set(), 2, 1)
  assert.equal(result?.group, '甲')
  assert.deepEqual(result?.order.map((r) => r.id), ['b', 'a', 'd', 'c'])
})

test('dropping under a collapsed group header appends to that group', () => {
  const collapsed = new Set(['乙'])
  const items = buildItems(rows, ['甲', '乙'], collapsed)
  // ['#甲','a','b','#乙','#','c']：把 a(1) 拖到 #乙 之后(3)
  const result = dropRow(items, rows, ['甲', '乙'], collapsed, 1, 3)
  assert.equal(result?.group, '乙')
  assert.deepEqual(result?.order.map((r) => `${r.id}:${r.group}`), ['b:甲', 'd:乙', 'a:乙', 'c:'])
})

test('dropping above the first header is rejected', () => {
  const items = buildItems(rows, ['甲'], new Set())
  assert.equal(dropRow(items, rows, ['甲'], new Set(), 1, 0), null)
})

test('column control widths follow the longest content', () => {
  assert.equal(textWidth('跟聊ab'), 38)
  assert.equal(selectWidth(['点名', '跟聊', '全收']), 60)
  assert.equal(selectWidth(['cc', 'cx']), 56)
  assert.equal(selectWidth(['device_agent', 'codex']), 120)
  assert.equal(inputWidth([]), 120)
  assert.equal(inputWidth(['x'.repeat(200)]), 420)
})

test('new group name avoids duplicates', () => {
  assert.equal(newGroupName(['甲']), '新分组')
  assert.equal(newGroupName(['新分组', '新分组2']), '新分组3')
})

