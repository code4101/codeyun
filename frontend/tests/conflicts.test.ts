import { test } from 'node:test'
import assert from 'node:assert/strict'
import { rebaseEach, resolveMine, rebaseObjects } from '../src/features/collaboration/objectState.ts'

const node = (text: string, color: string) => ({ uuid: 'n', text, color })
test('a conflicting object becomes a conflict while every other local change still merges', () => {
  const base = { n: node('原', 'red'), m: node('m', 'red') }
  const local = [{ id: 'n', before: base.n, after: node('我改', 'red') }, { id: 'm', before: base.m, after: node('m', 'blue') }]
  const remote = { n: node('他改', 'red'), m: base.m }
  const { changes, conflicts } = rebaseEach(base, local, remote, rebaseObjects)
  assert.deepEqual(changes.map(change => change.id), ['m'])
  assert.equal(conflicts.length, 1)
  assert.equal(conflicts[0].id, 'n'); assert.match(conflicts[0].message, /text/)
  assert.deepEqual(conflicts[0].theirs, node('他改', 'red'))
})
test('"use mine" puts only my edited fields back on the current object', () => {
  const conflict = { id: 'n', base: node('原', 'red'), mine: node('我改', 'red'), theirs: node('他改', 'red'), message: '' }
  assert.deepEqual(resolveMine(conflict, { ...node('他改', 'green') }), node('我改', 'green'), 'their later colour stays')
  assert.equal(resolveMine({ ...conflict, base: null }, node('他改', 'red'))?.text, '我改', 'created on both sides: whole object')
})

const rect = (x: number, w: number) => ({ uuid: 'n', collisionBox: { _: 'CollisionBox', shapes: [{ _: 'Rectangle', location: { _: 'Vector', x, y: 0 }, size: { _: 'Vector', x: w, y: 40 } }] } })
test('a re-measured size merges with a move; two moves conflict naming 位置', () => {
  const { changes, conflicts } = rebaseEach({ n: rect(0, 100) }, [{ id: 'n', before: rect(0, 100), after: rect(0, 160) }], { n: rect(300, 100) }, rebaseObjects)
  assert.equal(conflicts.length, 0)
  assert.deepEqual(changes[0].after, rect(300, 160))
  const moved = rebaseEach({ n: rect(0, 100) }, [{ id: 'n', before: rect(0, 100), after: rect(150, 100) }], { n: rect(300, 100) }, rebaseObjects)
  assert.match(moved.conflicts[0].message, /位置/)
  assert.deepEqual(resolveMine(moved.conflicts[0], rect(300, 180)), rect(150, 180), 'use mine: my position, their size')
})
