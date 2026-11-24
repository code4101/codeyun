import assert from 'node:assert/strict'
import test from 'node:test'
import { resourceAuthorAvatars } from '../src/standard/video/video-study/resourceAuthorAvatars.ts'
import type { ResourceNode } from '../src/components/resource-explorer/resourceTree.ts'

const first = { mid: 1, name: '思维实验室', face: 'first.png' }
const second = { mid: 2, name: '另一位作者', face: 'second.png' }
const directory = (id: string, name: string, children: ResourceNode[]): ResourceNode => ({ id, name, kind: 'directory', children })
const file = (id: string, resourceId = id): ResourceNode => ({ id, name: resourceId, kind: 'file', resourceId })

test('matching single-author folders show one avatar above series and date branches', () => {
  const folders = [{ id: 'creator', name: first.name, parent: null }, { id: 'series', name: '党史系列', parent: 'creator' }]
  const videos = [{ id: 'episode', parent: 'series', owner: first }]
  const nodes = [directory('creator', first.name, [directory('series', '党史系列', [directory('year', '2026 年', [file('alias', 'episode')])])])]
  assert.deepEqual([...resourceAuthorAvatars(nodes, videos, folders, new Map())], [['creator', first]])
})

test('virtual author groups suppress only the avatar in their own branch', () => {
  const videos = [{ id: 'episode', parent: null, owner: first }]
  const nodes = [directory('series', '系列', [directory('author', first.name, [directory('year', '2026 年', [file('grouped', 'episode')])])]), file('flat', 'episode')]
  assert.deepEqual([...resourceAuthorAvatars(nodes, videos, [], new Map([['author', first.mid]]))], [['author', first], ['flat', first]])
})

test('searching a mixed folder does not turn it into an author folder', () => {
  const folders = [{ id: 'mixed', name: first.name, parent: null }]
  const videos = [{ id: 'episode', parent: 'mixed', owner: first }, { id: 'hidden', parent: 'mixed', owner: second }]
  const nodes = [directory('mixed', first.name, [file('episode')])]
  assert.deepEqual([...resourceAuthorAvatars(nodes, videos, folders, new Map())], [['episode', first]])
})
