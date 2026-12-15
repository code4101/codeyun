import assert from 'node:assert/strict'
import test from 'node:test'
import { normalizeFenceLanguage, pickFencePlugin } from '../src/components/rich-text/fencePlugins/registry.ts'
import type { FencePlugin } from '../src/components/rich-text/fencePlugins/types.ts'

const Empty = () => null
const plugin = (id: string, languages: string[], priority?: number): FencePlugin => ({
  id, title: id, languages, priority, load: async () => ({ default: Empty }),
})

test('fence language matching is trimmed and case-insensitive', () => {
  assert.equal(normalizeFenceLanguage('  Mermaid '), 'mermaid')
  const mermaid = plugin('mermaid', ['Mermaid'])
  assert.equal(pickFencePlugin([mermaid], ' MERMAID '), mermaid)
  assert.equal(pickFencePlugin([mermaid], 'python'), undefined)
  assert.equal(pickFencePlugin([mermaid], '  '), undefined)
})

test('fence plugins resolve by highest priority then id', () => {
  const fallback = plugin('mermaid-basic', ['mermaid'], 10)
  const preferred = plugin('mermaid-visual', ['mermaid'], 100)
  assert.equal(pickFencePlugin([fallback, preferred], 'mermaid'), preferred)
  const second = plugin('mermaid-beta', ['mermaid'], 100)
  assert.equal(pickFencePlugin([preferred, second], 'mermaid'), second)
})

test('one plugin can serve several fence languages', () => {
  const diagrams = plugin('diagrams', ['mermaid', 'dot'])
  assert.equal(pickFencePlugin([diagrams], 'dot'), diagrams)
})
