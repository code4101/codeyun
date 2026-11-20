import test from 'node:test'
import assert from 'node:assert/strict'
import { pdfOutlineTarget } from '../src/standard/library/resource-view/pdfOutlineTarget.ts'

const entries = [
  { id: 'chapter', page: 29, level: 0 },
  { id: '1.1', page: 30, level: 1 },
  { id: '1.2', page: 32, level: 1 },
  { id: '1.3', page: 34, level: 1 },
  { id: 'next', page: 51, level: 0 },
]

test('chapter and section clicks return only a jump page, with no end boundary', () => {
  assert.equal(pdfOutlineTarget(entries, 'chapter', 542), 29)
  assert.equal(pdfOutlineTarget(entries, '1.1', 542), 30)
  assert.equal(pdfOutlineTarget(entries, '1.2', 542), 32)
  assert.equal(pdfOutlineTarget(entries, 'missing', 542), null)
})

test('unlocated groups jump to a descendant and never to an unrelated chapter', () => {
  assert.equal(pdfOutlineTarget([
    { id: 'group', page: null, level: 0 },
    { id: 'child', page: 10, level: 1 },
  ], 'group', 542), 10)
  assert.equal(pdfOutlineTarget([
    { id: 'group', page: null, level: 0 },
    { id: 'peer', page: 51, level: 0 },
  ], 'group', 542), null)
})

