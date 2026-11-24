import assert from 'node:assert/strict'
import test from 'node:test'
import { bilibiliImportScope } from '../src/standard/video/video-study/bilibiliImportScope.ts'

const folders = [
  { id: 'author-folder', name: '飞天闪客', parent: null },
  { id: 'curated-folder', name: '精选', parent: 'author-folder' },
]
const videos = [
  { id: 'BV17C4P6CE5f', parent: 'curated-folder', owner: { mid: 325864133, name: '飞天闪客' },
    series: [{ id: 'bilibili:44' }, { id: 'manual:精选' }] },
]

test('passes the full selected branch and its actual destination', () => {
  const path = [['year', '2026'], ['author', '325864133'], ['month', '11']] as const
  assert.deepEqual(bilibiliImportScope({ parent: 'curated-folder', path }, folders, videos),
    { parent: 'curated-folder', mid: 325864133, year: 2026, month: 11 })
  assert.deepEqual(bilibiliImportScope({ parent: null, path: [...path, ['series', 'bilibili:44']] }, folders, videos),
    { parent: null, mid: 325864133, year: 2026, month: 11, collection_id: '44', collection_seed: videos[0].id })
})

test('binds physical author folders and requires a source for calendar or series branches', () => {
  assert.deepEqual(bilibiliImportScope({ parent: 'author-folder', path: [['year', '2026']] }, folders, videos),
    { parent: 'author-folder', year: 2026, mid: 325864133 })
  assert.equal(bilibiliImportScope({ parent: 'curated-folder', path: [] }, folders, videos), undefined)
  assert.equal(bilibiliImportScope({ parent: null, path: [['year', '2026']] }, folders, videos), undefined)
  assert.equal(bilibiliImportScope({ parent: 'author-folder', path: [['series', 'manual:精选']] }, folders, videos), undefined)
  assert.equal(bilibiliImportScope({ parent: 'author-folder', path: [['year', null]] }, folders, videos), undefined)
})
