import { test } from 'node:test'
import assert from 'node:assert/strict'
import { historyInverse, toWire, changed } from '../src/collaboration/objectState.ts'

const box = (x: number) => ({ _: 'CollisionBox', shapes: [{ x, y: 0 }] })
const node = (text: string, x: number, updatedAt: number) => ({ uuid: 'n', text, collisionBox: box(x), createdAt: 1, updatedAt })

test('my rename is undoable after someone else moved the node; only the title travels', () => {
  const step = [{ id: 'n', before: node('旧', 0, 10), after: node('新', 0, 20) }]
  const current = { n: node('新', 300, 30) }  // another page dragged it afterwards
  const inverse = historyInverse(step, current)
  assert.deepEqual(changed(current, inverse).n, node('旧', 300, 30), 'position and timestamps of the other edit stay')
  const [wire] = toWire(inverse) as any[]
  assert.deepEqual(Object.keys(wire.patch), ['text'])
  assert.deepEqual(wire.base, { text: '新' })
})

test('undo is refused, naming the field, when someone else changed the same field', () => {
  const step = [{ id: 'n', before: node('旧', 0, 10), after: node('新', 0, 20) }]
  assert.throws(() => historyInverse(step, { n: node('别人改的', 0, 30) }), /标题 已被其他人修改/)
  assert.throws(() => historyInverse([{ id: 'n', before: node('a', 0, 1), after: node('a', 5, 2) }], { n: node('a', 9, 3) }), /位置\/大小 已被其他人修改/)
})

test('timestamps alone never block; creation and deletion stay whole-object', () => {
  const step = [{ id: 'n', before: node('旧', 0, 10), after: node('新', 0, 20) }]
  assert.doesNotThrow(() => historyInverse(step, { n: node('新', 0, 99) }))
  const created = [{ id: 'n', before: null, after: node('新', 0, 20) }]
  assert.deepEqual(historyInverse(created, { n: node('新', 0, 20) }), [{ id: 'n', before: node('新', 0, 20), after: null }])
  assert.throws(() => historyInverse(created, { n: node('新', 50, 21) }), /不能直接撤销/)
  const deleted = [{ id: 'n', before: node('新', 0, 20), after: null }]
  assert.deepEqual(historyInverse(deleted, {}), [{ id: 'n', before: null, after: node('新', 0, 20) }])
  assert.throws(() => historyInverse(step, {}), /已被其他人删除/)
})

test('nested key order is not a change of the field', () => {
  const step = [{ id: 'n', before: node('旧', 0, 10), after: node('新', 0, 20) }]
  const reordered = { ...node('新', 0, 30), collisionBox: { shapes: [{ y: 0, x: 0 }], _: 'CollisionBox' } }
  assert.doesNotThrow(() => historyInverse(step, { n: reordered }))
})
