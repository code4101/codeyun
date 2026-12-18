import assert from 'node:assert/strict'
import test from 'node:test'
import {
  isQuotaBlockVisible, isQuotaRowVisible, toggleQuotaVisibility,
} from './quotaVisibility.ts'

const OPENAI_BLOCKS = ['openai:codex', 'openai:api']

test('hiding one OpenAI column keeps the card row visible', () => {
  const hidden = toggleQuotaVisibility([], 'openai', 'openai:api', false, OPENAI_BLOCKS)
  assert.deepEqual(hidden, ['openai:api'])
  assert.equal(isQuotaRowVisible(hidden, 'openai', OPENAI_BLOCKS), true)
  assert.equal(isQuotaBlockVisible(hidden, 'openai', 'openai:codex'), true)
  assert.equal(isQuotaBlockVisible(hidden, 'openai', 'openai:api'), false)
})

test('hiding every column hides the card row', () => {
  let hidden = toggleQuotaVisibility([], 'openai', 'openai:api', false, OPENAI_BLOCKS)
  hidden = toggleQuotaVisibility(hidden, 'openai', 'openai:codex', false, OPENAI_BLOCKS)
  assert.equal(isQuotaRowVisible(hidden, 'openai', OPENAI_BLOCKS), false)
})

test('row switch hides the whole card and restoring it reveals every column', () => {
  let hidden = toggleQuotaVisibility([], 'openai', 'openai:api', false, OPENAI_BLOCKS)
  hidden = toggleQuotaVisibility(hidden, 'openai', 'openai', false, OPENAI_BLOCKS)
  assert.equal(isQuotaRowVisible(hidden, 'openai', OPENAI_BLOCKS), false)
  assert.equal(isQuotaBlockVisible(hidden, 'openai', 'openai:codex'), false)

  hidden = toggleQuotaVisibility(hidden, 'openai', 'openai', true, OPENAI_BLOCKS)
  assert.deepEqual(hidden, [])
  assert.equal(isQuotaRowVisible(hidden, 'openai', OPENAI_BLOCKS), true)
  assert.equal(isQuotaBlockVisible(hidden, 'openai', 'openai:api'), true)
})

test('showing one column of a hidden row keeps sibling columns hidden', () => {
  const hidden = toggleQuotaVisibility(['openai', 'hahamodel'], 'openai',
    'openai:codex', true, OPENAI_BLOCKS)
  assert.deepEqual(hidden, ['hahamodel', 'openai:api'])
  assert.equal(isQuotaBlockVisible(hidden, 'openai', 'openai:codex'), true)
  assert.equal(isQuotaBlockVisible(hidden, 'openai', 'openai:api'), false)
})

test('restoring an OpenCode row clears credential-specific hidden columns', () => {
  const hidden = toggleQuotaVisibility(
    ['hahamodel', 'opencode:go1', 'opencode:go2'], 'opencode', 'opencode', true,
    ['opencode:go1', 'opencode:go2'],
  )
  assert.deepEqual(hidden, ['hahamodel'])
})
