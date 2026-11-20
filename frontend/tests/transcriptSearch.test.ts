import assert from 'node:assert/strict'
import { test } from 'node:test'
import { transcriptSearch } from '../src/standard/video/video-study/transcriptSearch.ts'

test('highlights every literal match and preserves source text', () => {
  const parts = ['笛卡尔说', '再说笛卡尔 AI ai <b>.*']
  const chunks = transcriptSearch(parts, ' 笛卡尔 ')
  assert.deepEqual(chunks.map(c => c.map(x => x.text).join('')), parts)
  assert.equal(chunks.flat().filter(c => c.match).length, 2)
  assert.equal(transcriptSearch(parts, 'aI').flat().filter(c => c.match).length, 2)
  assert.deepEqual(transcriptSearch(parts, '.*').flat().filter(c => c.match).map(c => c.text), ['.*'])
  assert.equal(transcriptSearch(parts, ' ').flat().some(c => c.match), false)
})

test('a match spanning timed sentences highlights both without changing their boundaries', () => {
  assert.deepEqual(transcriptSearch(['这是笛', '卡尔说的话'], '笛卡尔'), [
    [{ text: '这是', match: false }, { text: '笛', match: true }],
    [{ text: '卡尔', match: true }, { text: '说的话', match: false }],
  ])
})
