import assert from 'node:assert/strict'
import test from 'node:test'
import { activePdfOutline, buildPdfOutline, editPdfOutline, visiblePdfOutline } from './pdfOutlineTree.ts'

const entries = [
  { id: 'a', title: 'First', page: 1, level: 0 },
  { id: 'b', title: 'First child', page: 1, level: 1 },
  { id: 'c', title: 'Second', page: 3, level: 0 },
]

test('normalizes skipped levels and finds the deepest bookmark on a shared page', () => {
  const { roots } = buildPdfOutline([entries[0]!, { ...entries[1]!, level: 8 }, entries[2]!])
  assert.equal(roots[0]?.children[0]?.level, 1)
  assert.equal(activePdfOutline(entries, 2), 'b')
  assert.deepEqual(visiblePdfOutline(roots, new Set(['a']), 2).map(row => row.node.id), ['a', 'c'])
  assert.deepEqual(visiblePdfOutline(roots, new Set(['a']), 0).map(row => row.node.id), ['a', 'b', 'c'])
})

test('moves subtrees as a unit and rejects dropping into their descendants', () => {
  assert.equal(editPdfOutline(entries, { kind: 'move', id: 'a', targetId: 'b', position: 'inside' }), null)
  assert.deepEqual(editPdfOutline(entries, { kind: 'move', id: 'a', targetId: 'c', position: 'inside' })
    ?.map(({ id, level }) => [id, level]), [['c', 0], ['a', 1], ['b', 2]])
  assert.deepEqual(editPdfOutline(entries, { kind: 'step', id: 'b', direction: 'left' })?.map(({ level }) => level), [0, 0, 0])
  assert.deepEqual(editPdfOutline(entries, { kind: 'delete', id: 'a' })?.map(({ id }) => id), ['c'])
  assert.equal(entries[1]?.level, 1)
})
