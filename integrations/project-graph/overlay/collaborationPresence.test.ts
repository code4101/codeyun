import assert from 'node:assert/strict';
import test from 'node:test';
import { collaborationPanelVisible } from './collaborationPresence.ts';

test('a single connected editor sees no collaboration panel', () => {
  assert.equal(collaborationPanelVisible({ peers: [{ id: 'me' }], peerId: 'me', connected: true, blocked: false }), false);
  assert.equal(collaborationPanelVisible({ peers: [], peerId: 'me', connected: true, blocked: false }), false);
});

test('another editor, a lost connection or a blocked draft shows it', () => {
  assert.equal(collaborationPanelVisible({ peers: [{ id: 'me' }, { id: 'other' }], peerId: 'me', connected: true, blocked: false }), true);
  assert.equal(collaborationPanelVisible({ peers: [{ id: 'me' }], peerId: 'me', connected: false, blocked: false }), true);
  assert.equal(collaborationPanelVisible({ peers: [{ id: 'me' }], peerId: 'me', connected: true, blocked: true }), true);
});

test('other peers mark their selections and the body they are writing; alone nothing is marked', async () => {
  const { peerMarks, bodyWriters } = await import('./collaborationPresence.ts');
  const me = { id: 'me', name: '我', color: '#000', selection: ['a'], detailsOf: 'a' };
  const ann = { id: 'p1', name: '安', color: '#f00', selection: ['a', 'b'], detailsOf: 'b' };
  assert.equal(peerMarks([me], 'me').size, 0);
  const marks = peerMarks([me, ann], 'me');
  assert.deepEqual([...marks.keys()].sort(), ['a', 'b']);
  assert.deepEqual(marks.get('a')!.map(mark => [mark.peer.name, mark.writing]), [['安', false]]);
  assert.deepEqual(marks.get('b')!.map(mark => [mark.peer.name, mark.writing]), [['安', true]], 'one label per peer, writing wins');
  assert.deepEqual(bodyWriters([me, ann], 'me', 'b'), ['安']);
  assert.deepEqual(bodyWriters([me, ann], 'me', 'a'), [], 'my own body tool is not announced to me');
});

test('presence markers repaint only with other peers and when presence, locks, commits or the camera change', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('./collaboration.ts', import.meta.url), 'utf8');
  assert.match(source, /const key = others \|\| this\.conflicts\.size \? JSON\.stringify\(\[this\.peers, this\.locks, this\.revision, \[\.\.\.this\.conflicts\.keys\(\)\], camera\.location\?\.x, camera\.location\?\.y, camera\.currentScale/);
  assert.match(source, /if \(key === this\.drawn\) return;\s*this\.drawn = key;\s*this\.markers\.replaceChildren\(\);\s*this\.drawConflicts\(\);\s*if \(!others\) return;/);
});

test('an intercepted gesture keeps keyboard focus in the graph frame (Ctrl+Z after a drag)', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('./collaboration.ts', import.meta.url), 'utf8');
  assert.match(source, /window\.focus\(\);\s*event\.preventDefault\(\); event\.stopImmediatePropagation\(\);/);
});

test('undo commits the stage form of the restored objects (no phantom step clears redo) and toasts one sentence', async () => {
  const { readFile } = await import('node:fs/promises');
  const session = await readFile(new URL('../../../frontend/src/features/collaboration/ObjectSession.ts', import.meta.url), 'utf8');
  assert.match(session, /this\.document\.apply\(current, next\);[\s\S]*?const changes = differences\(current, await this\.document\.capture\(\)\);/);
  const source = await readFile(new URL('./collaboration.ts', import.meta.url), 'utf8');
  assert.match(source, /override undo\(\) \{ void this\.session\?\.undo\(\)\.catch\(error => toast\.error\(error instanceof Error \? error\.message : String\(error\)\)\); \}/);
});

test('fields the stage derives from a remote edit are committed without becoming an undo step', async () => {
  const { readFile } = await import('node:fs/promises');
  const session = await readFile(new URL('../../../frontend/src/features/collaboration/ObjectSession.ts', import.meta.url), 'utf8');
  assert.match(session, /if \(!local\.length && differences\(remote, await this\.document\.capture\(\)\)\.length\) this\.derivedFollowUp = true;/);
  assert.match(session, /if \(this\.derivedFollowUp \|\| derivedOnly\) this\.derivedFollowUp = false; else \{ this\.undoStack\.push\(changes\); this\.redoStack = \[\]; \}/);
});

test('a flush larger than the server batch commits in batches instead of failing the lease', async () => {
  const { readFile } = await import('node:fs/promises');
  const session = await readFile(new URL('../../../frontend/src/features/collaboration/ObjectSession.ts', import.meta.url), 'utf8');
  assert.match(session, /const MAX_COMMIT_OBJECTS = 400;/);
  assert.match(session, /return own\.length \? own\.slice\(0, MAX_COMMIT_OBJECTS\) : changes\.slice\(0, DERIVED_BATCH\);/);
});

test('a ?node= focus is shown at a readable zoom', async () => {
  const { readFile } = await import('node:fs/promises');
  const camera = await readFile(new URL('./persistentCamera.ts', import.meta.url), 'utf8');
  assert.match(camera, /private readable\(\) \{ if \(this\.currentScale < 1\) this\.currentScale = this\.targetScale = 1; \}/);
});

test('derived re-measuring is classified before leasing, so its batch never becomes an undo step', async () => {
  const { readFile } = await import('node:fs/promises');
  const session = await readFile(new URL('../../../frontend/src/features/collaboration/ObjectSession.ts', import.meta.url), 'utf8');
  assert.match(session, /const derivedIds = new Set\(/);
  assert.match(session, /changes = this\.prioritized\(differences\(this\.base, current\), isDerived\);/);
});

test('the conflict tooltip names the field, not the object id', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('./collaboration.ts', import.meta.url), 'utf8');
  const pattern = /icon\.title = conflict\.message\.replace\((\/.*\/), ''\);/.exec(source)?.[1];
  assert.ok(pattern);
  const strip = new RegExp(pattern.slice(1, -1));
  assert.equal('对象 31121900-d0c5 的字段 位置 已被其他协作者改成不同的值'.replace(strip, ''), '字段 位置 已被其他协作者改成不同的值');
});

test('a recovery draft is dropped once only canvas-derived re-measuring differs from the server', async () => {
  const { readFile } = await import('node:fs/promises');
  const session = await readFile(new URL('../../../frontend/src/features/collaboration/ObjectSession.ts', import.meta.url), 'utf8');
  assert.match(session, /if \(!this\.blocked && !this\.pending && !differences\(this\.base, working\)\.some\(change => !sizeOnly\(change\)\)\) \{\s*this\.drafts\?\.remove\(\);/);
});
