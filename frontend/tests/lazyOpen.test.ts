import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { lazyOpen, LAZY_SNAPSHOT_MS } from '../src/features/collaboration/lazyOpen.ts'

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
  const editor = await readFile(new URL('../src/plugins/modules/project-graph/graphCanvasController.ts', import.meta.url), 'utf8')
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


test('entering edit mode (or the hand-over to a new document) focuses the body through PlateEditor.focus()', async () => {
  const host = await readFile(new URL('../src/components/rich-text/plateFrameController.ts', import.meta.url), 'utf8')
  assert.match(host, /function focus\(\) \{\s*if \(ready && !options\.readOnly\) post\('focus'\)\s*else focusPending = true/, 'not yet editable: the next editable load carries it')
  assert.match(host, /const focus = focusPending && !options\.readOnly/)
  assert.doesNotMatch(host, /old\[2\] === true/, 'a read-only flip alone never steals focus')
  const tool = await readFile(new URL('../src/plugins/modules/project-graph/nodeDetailsController.ts', import.meta.url), 'utf8')
  // Entry/handoff focus is exercised by projectGraphNodeDetailsTool.test.mjs;
  // a double-click may instead place the caret at the user's selected point.
  assert.match(tool, /watch\(handoff, [\s\S]*?focusBody\(\)/)
  for (const file of ['../src/features/notes/components/NoteDocumentEditor.tsx', '../src/features/notes/components/SharedNoteEditor.tsx'])
    assert.match(await readFile(new URL(file, import.meta.url), 'utf8'), /focus/)
  const frame = await readFile(new URL('../../integrations/project-graph/overlay/plateEntry.tsx', import.meta.url), 'utf8')
  assert.match(frame, /message\.type === 'focus'\) \{ focusStart\(generation\)/)
  assert.match(frame, /if \(focus && !readonly\) focusStart\(currentGeneration\)/)
})

test('body editing is the intersection of graph and document permissions, with a stated reason', async () => {
  const tool = await readFile(new URL('../src/plugins/modules/project-graph/nodeDetailsController.ts', import.meta.url), 'utf8')
  assert.match(tool, /const graphWritable = computed\(\(\) => !!props\.node && !props\.readOnly && !props\.node\.graphReadOnly\)/)
  assert.match(tool, /if \(body\.value\.kind === 'linked'\) return graphWritable\.value && Boolean\(currentLinked\.value\?\.editable\)/)
  assert.match(tool, /'导图只读，正文不可编辑'/)
  assert.match(tool, /'正文未授权编辑'/)
  const panel = await readFile(new URL('../src/plugins/modules/project-graph/NodeDetailsPanel.tsx', import.meta.url), 'utf8')
  assert.match(panel, /view\.readOnlyReason && <p .*role="status"/)
  const collaboration = await readFile(new URL('../../integrations/project-graph/overlay/collaboration.ts', import.meta.url), 'utf8')
  assert.match(collaboration, /graphReadOnly: this\.readOnly/, 'the role, not a node lease, decides graph writability for the body')
})

test('idle render pause is on by default once (v3, also re-enabling pages v2 switched off); the user setting wins afterwards', async () => {
  const entry = await readFile(new URL('../../integrations/project-graph/overlay/entry.tsx', import.meta.url), 'utf8')
  assert.match(entry, /if \(!localStorage\.getItem\('codeyun\.pg\.idle-render-pause\.v3'\)\) \{\s*Settings\.isPauseRenderWhenManipulateOvertime = true;/)
  assert.doesNotMatch(entry, /isPauseRenderWhenManipulateOvertime = false/)
  const graph = await readFile(new URL('../../integrations/project-graph/overlay/graphDocument.ts', import.meta.url), 'utf8')
  assert.match(graph, /project\.controller\.resetCountdownTimer\(\);\s*project\.renderer\.tick\(\);/, 'applied remote edits wake the renderer')
})

test('the ordinary-mode autosave fingerprint is skipped while the canvas is untouched (10 s sweep)', async () => {
  const entry = await readFile(new URL('../../integrations/project-graph/overlay/entry.tsx', import.meta.url), 'utf8')
  assert.match(entry, /if \(touched === checkedTouch && !textEditing\(\) && \+\+sweep < 10\) return;/)
})

test('an idle-paused canvas still repaints every 2 s and host body edits wake it', async () => {
  const entry = await readFile(new URL('../../integrations/project-graph/overlay/entry.tsx', import.meta.url), 'utf8')
  assert.match(entry, /project\.controller\.isManipulateOverTime\(\)\)\s*\(project\.renderer as unknown as \{ tick_\(\): void \}\)\.tick_\(\);\s*\}, 2000\);/)
  const details = await readFile(new URL('../../integrations/project-graph/overlay/selectionDetails.tsx', import.meta.url), 'utf8')
  assert.match(details, /project\.historyManager\.recordStep\(\);\s*\/\/ A host body edit[^\n]*\n\s*project\.controller\.resetCountdownTimer\(\); project\.renderer\.tick\(\);/)
})

test('pointer, wheel, key and touch input wake an idle-paused renderer before PG handles it', async () => {
  const entry = await readFile(new URL('../../integrations/project-graph/overlay/entry.tsx', import.meta.url), 'utf8')
  assert.match(entry, /for \(const type of \['pointermove', 'pointerdown', 'wheel', 'keydown', 'touchstart', 'touchmove'\]\)\s*window\.addEventListener\(type, \(\) => \{\s*if \(!project\.controller\.isManipulateOverTime\(\)\) return;\s*project\.controller\.resetCountdownTimer\(\); project\.renderer\.tick\(\);\s*\}, \{ capture: true, passive: true \}\);/)
})

test('a ?node= focus stays centred through the opening resets of a multi-node graph', async () => {
  const entry = await readFile(new URL('../../integrations/project-graph/overlay/entry.tsx', import.meta.url), 'utf8')
  assert.match(entry, /\(project\.camera as PersistentCamera\)\.focus\(shape\.center\);/)
  const camera = await readFile(new URL('../../integrations/project-graph/overlay/persistentCamera.ts', import.meta.url), 'utf8')
  assert.match(camera, /override reset\(\) \{\s*super\.reset\(\);\s*if \(this\.focusPoint\) \{ this\.location = this\.focusPoint\.clone\(\);/)
  assert.match(camera, /saved\.y\);[\s\S]*?if \(this\.focusPoint\) \{ this\.location = this\.focusPoint\.clone\(\);/, 'a saved view does not override the focus')
})

test('the shared note editor chunk loads when a linked body is first shown, not with the canvas', async () => {
  const panel = await readFile(new URL('../src/plugins/modules/project-graph/NodeDetailsPanel.tsx', import.meta.url), 'utf8')
  assert.match(panel, /view\.linkedNeeded && [\s\S]*?<LinkedEditor ref=/)
  const tool = await readFile(new URL('../src/plugins/modules/project-graph/nodeDetailsController.ts', import.meta.url), 'utf8')
  assert.match(tool, /watch\(\(\) => documentId\.value, id => \{ if \(id\) linkedNeeded\.value = true \}, \{ immediate: true \}\)/)
  const workspace = await readFile(new URL('../src/plugins/modules/project-graph/graphWorkspaceController.ts', import.meta.url), 'utf8')
  assert.match(workspace, /requestIdleCallback\(warm/, 'still prefetched when idle')
})
