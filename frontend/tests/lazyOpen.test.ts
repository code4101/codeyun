import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { lazyOpen, LAZY_SNAPSHOT_MS } from '../src/collaboration/lazyOpen.ts'

test('lazy open uses the snapshot when it arrives in time', async () => {
  let full = 0
  assert.equal(await lazyOpen(Promise.resolve(), 50, async () => { full++ }), 'snapshot')
  assert.equal(full, 0, 'no PRG download')
})

test('lazy open falls back to the full read when the snapshot times out', async () => {
  let full = 0
  const started = Date.now()
  assert.equal(await lazyOpen(new Promise(() => {}), 30, async () => { full++ }), 'fallback')
  assert.equal(full, 1)
  assert.ok(Date.now() - started < 1000)
})

test('lazy open falls back at once when the connection is refused', async () => {
  let full = 0
  const started = Date.now()
  assert.equal(await lazyOpen(Promise.reject(new Error('refused')), 10_000, async () => { full++ }), 'fallback')
  assert.equal(full, 1)
  assert.ok(Date.now() - started < 1000, 'does not wait for the timeout')
})

test('a failing fallback surfaces as an open error instead of a blank canvas', async () => {
  await assert.rejects(lazyOpen(Promise.reject(new Error('refused')), 10, async () => { throw new Error('文档读取失败') }), /文档读取失败/)
  assert.equal(LAZY_SNAPSHOT_MS, 8000)
})

test('lazy open is on by default with a localStorage escape hatch; the fallback forces content', async () => {
  const storage = await readFile(new URL('../src/plugins/modules/project-graph/storage.ts', import.meta.url), 'utf8')
  assert.match(storage, /getItem\('codeyun\.project-graph\.lazyObjectOpen'\) !== '0'/)
  assert.match(storage, /lazyObjectOpen\(\) && !options\?\.content \? '\?content=false' : ''/)
  const editor = await readFile(new URL('../src/plugins/modules/project-graph/ProjectGraphEditor.vue', import.meta.url), 'utf8')
  assert.match(editor, /const lazy = !!collaboration && !!document\?\.collaborative && !document\.bytes\.length/, 'ordinary PRG graphs (with bytes) are never lazy')
  assert.match(editor, /message\.type === 'full-content'[\s\S]*?storage\.read\(props\.documentId, \{ content: true \}\)/)
  const entry = await readFile(new URL('../../integrations/project-graph/overlay/entry.tsx', import.meta.url), 'utf8')
  const wait = entry.indexOf('await lazyOpen('), status = entry.indexOf("send('status', { state: initialBytes"), presented = entry.indexOf("send('presented')")
  assert.ok(wait > 0 && wait < status && status < presented, 'loading surface stays until content; ?node= focus follows the status')
  assert.match(entry, /if \(lazy\) \(project\.camera as PersistentCamera\)\.defer\(\)/)
  assert.ok(entry.indexOf('.release()') > wait, 'first camera view is taken after the content arrives')
  const camera = await readFile(new URL('../../integrations/project-graph/overlay/persistentCamera.ts', import.meta.url), 'utf8')
  assert.match(camera, /if \(this\.deferred \|\| this\.initialized/)
})

test('body tool access does not need the node lease, so viewing a body never blocks another page', async () => {
  const entry = await readFile(new URL('../../integrations/project-graph/overlay/entry.tsx', import.meta.url), 'utf8')
  assert.match(entry, /configureDetailsAccess\(id => collaboration!\.detailsAccess\(id\)\)/)
  assert.doesNotMatch(entry, /collaboration\.select\(/, 'a ?node= focus must not take the node lease')
  const collaboration = await readFile(new URL('../../integrations/project-graph/overlay/collaboration.ts', import.meta.url), 'utf8')
  assert.match(collaboration, /readOnly: this\.readOnly \|\| !this\.connected \|\| this\.blocked \|\| !!access\.lockedBy/)
})


test('entering edit mode asks the body editor frame to focus the first block', async () => {
  const host = await readFile(new URL('../src/components/PlateEditor.vue', import.meta.url), 'utf8')
  assert.match(host, /load\(lastContent \|\| props\.modelValue, old\[2\] === true && !value\[2\]\)/, 'only the read-only → editable switch focuses')
  assert.match(host, /focus: focus && !props\.readOnly/)
  const frame = await readFile(new URL('../../integrations/project-graph/overlay/plateEntry.tsx', import.meta.url), 'utf8')
  assert.match(frame, /if \(focus && !readonly\) setTimeout\([\s\S]*?element\.focus\(\)/)
})
