import assert from 'node:assert/strict'
import test from 'node:test'
import { build } from 'esbuild'
import { fileURLToPath } from 'node:url'

const compiled = await build({ entryPoints: [fileURLToPath(new URL('../../integrations/project-graph/overlay/saveMerge.ts', import.meta.url))], bundle: true, write: false, format: 'esm', platform: 'node' })
const { reconcileSaved } = await import(`data:text/javascript;base64,${Buffer.from(compiled.outputFiles[0].text).toString('base64')}`)

test('adopts remote fields and retains typing made during persistence', () => {
  const base = { a: { title: 'old', details: [{ children: [{ text: 'body' }] }] }, '@order': { value: ['a'] } }
  const local = structuredClone(base), saved = structuredClone(base)
  local.a.details[0].children[0].text = 'typing continued'
  saved.a.title = 'other page'
  const result = reconcileSaved(base, local, saved)
  assert.equal(result.a.title, 'other page')
  assert.equal(result.a.details[0].children[0].text, 'typing continued')
  assert.equal(base.a.title, 'old')
})

test('independent paragraphs merge; overlapping in-flight text is retained as a recoverable conflict', () => {
  const base = [{ children: [{ text: 'first' }] }, { children: [{ text: 'second' }] }]
  const local = structuredClone(base), saved = structuredClone(base)
  local[0].children[0].text = 'local'
  saved[1].children[0].text = 'remote'
  assert.deepEqual(reconcileSaved(base, local, saved), [local[0], saved[1]])
  saved[0].children[0].text = 'conflict'
  assert.throws(() => reconcileSaved(base, local, saved), /草稿已保留/)
  assert.equal(local[0].children[0].text, 'local')
})

test('remote additions and derived timestamps do not lose local changes', () => {
  const base = { a: { title: 'old', updatedAt: 1 } }, local = { a: { title: 'typing', updatedAt: 3 } }
  const saved = { a: { title: 'old', updatedAt: 2 }, b: { title: 'remote' } }
  assert.deepEqual(reconcileSaved(base, local, saved), { a: { title: 'typing', updatedAt: 3 }, b: saved.b })
})

test('typing in a different span of the same text leaf survives the merge response', () => {
  assert.equal(reconcileSaved('今天学习，明天复习', '今天认真学习，明天复习', '今天学习，明天及时复习'), '今天认真学习，明天及时复习')
  assert.throws(() => reconcileSaved('正文', '本地正文', '远端正文'), /草稿已保留/)
})
