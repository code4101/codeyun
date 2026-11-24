import assert from 'node:assert/strict'
import test from 'node:test'
import { createCanonicalMatcher } from '../src/router/canonicalPaths.ts'

test('a static or required route outranks a broader optional route', () => {
  const match = createCanonicalMatcher([
    { canonicalPath: '/catalog/:id?', name: 'optional' },
    { canonicalPath: '/catalog/:id', name: 'required' },
    { canonicalPath: '/catalog/new', name: 'static' },
    { canonicalPath: '/catalog/:id/notes', name: 'notes' },
  ])
  assert.equal(match('/catalog')?.page.name, 'optional')
  assert.equal(match('/catalog/new')?.page.name, 'static')
  assert.equal(match('/catalog/123')?.page.name, 'required')
  assert.equal(match('/catalog/123/notes')?.page.name, 'notes')
  assert.equal(match('/catalog//notes'), undefined)
})
