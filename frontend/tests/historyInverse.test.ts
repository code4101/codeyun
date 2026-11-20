import { test } from 'node:test'
import assert from 'node:assert/strict'
import { historyInverse, toWire, changed } from '../src/features/collaboration/objectState.ts'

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

const rect = (x: number, w: number) => ({ _: 'CollisionBox', shapes: [{ _: 'Rectangle', location: { _: 'Vector', x, y: 0 }, size: { _: 'Vector', x: w, y: 40 } }] })
const rbox = (text: string, x: number, w: number, updatedAt: number) => ({ uuid: 'n', text, collisionBox: rect(x, w), createdAt: 1, updatedAt })

test('undoing a drag restores only the position; a size from someone else’s rename stays', () => {
  const step = [{ id: 'n', before: rbox('原', 0, 100, 10), after: rbox('原', 300, 100, 20) }]
  const current = { n: rbox('Agent改名后更长', 300, 180, 30) }  // renamed elsewhere: text auto-fit widened it
  const restored = changed(current, historyInverse(step, current)).n
  assert.deepEqual(restored.collisionBox, rect(0, 180))
  assert.equal(restored.text, 'Agent改名后更长')
  // redo of that undo puts the position back and still keeps the size
  const undoStep = [{ id: 'n', before: current.n, after: restored }]
  assert.deepEqual(changed({ n: restored }, historyInverse(undoStep, { n: restored })).n.collisionBox, rect(300, 180))
})

test('a position someone else changed refuses the undo naming 位置; a size step names 大小', () => {
  const drag = [{ id: 'n', before: rbox('原', 0, 100, 10), after: rbox('原', 300, 100, 20) }]
  assert.throws(() => historyInverse(drag, { n: rbox('原', 999, 100, 30) }), /^Error: 位置 已被其他人修改/)
  const resize = [{ id: 'n', before: rbox('原', 0, 100, 10), after: rbox('原', 0, 200, 20) }]
  assert.throws(() => historyInverse(resize, { n: rbox('原', 0, 250, 30) }), /大小 已被其他人修改/)
  assert.doesNotThrow(() => historyInverse(resize, { n: rbox('原', 500, 200, 30) }), 'a move by someone else does not block undoing my resize')
})
