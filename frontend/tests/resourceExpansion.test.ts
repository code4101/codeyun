import assert from 'node:assert/strict'
import test from 'node:test'
import { isResourceExpanded, loadResourceExpansion, saveResourceExpansion } from '../src/components/resource-explorer/resourceExpansion.ts'

test('restores explicit expansion and collapse only in the saved scope', () => {
  const data = new Map<string, string>()
  const storage = { getItem: (key: string) => data.get(key) ?? null, setItem: (key: string, value: string) => data.set(key, value) }
  saveResourceExpansion('bilibili:owner', new Map([['series', false], ['author/year', true]]), storage)
  const restored = loadResourceExpansion('bilibili:owner', storage)
  const revealed = new Set(['series', 'selected'])
  const temporary = new Set<string>()
  assert.equal(isResourceExpanded('series', restored, revealed, temporary), false)
  assert.equal(isResourceExpanded('author/year', restored, revealed, temporary), true)
  assert.equal(isResourceExpanded('selected', restored, revealed, temporary), true)
  assert.equal(loadResourceExpansion('chan:owner', storage).size, 0)
  assert.equal(loadResourceExpansion('bilibili:other', storage).size, 0)
  data.set('invalid', '[null,["series",false],["author/year","true"]]')
  assert.deepEqual([...loadResourceExpansion('invalid', storage)], [['series', false]])
})

test('search and drag preview can expand a folder without changing its saved collapse', () => {
  const choices = new Map([['series', false]])
  const revealed = new Set<string>()
  const temporary = new Set<string>()
  assert.equal(isResourceExpanded('series', choices, revealed, temporary, new Map()), true)
  assert.equal(isResourceExpanded('series', choices, revealed, temporary, new Map([['series', false]])), false)
  temporary.add('series')
  assert.equal(isResourceExpanded('series', choices, revealed, temporary), true)
  temporary.clear()
  assert.equal(isResourceExpanded('series', choices, revealed, temporary), false)
})
