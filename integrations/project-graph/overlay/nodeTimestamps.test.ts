import { test } from 'node:test';
import assert from 'node:assert/strict';
import { NodeTimestamps, nodeTimes, nodeHistoryMatches, completeNodeTimes } from './nodeTimestamps.ts';
import { objectsToStage, stageToObjects } from './graphObjects.ts';
import { changeGallery } from '../../../frontend/src/plugins/modules/project-graph/gallery.ts';
const graph = (text = 'hello') => ({ n: { _: 'TextNode', uuid: 'n', text }, '@order': { value: ['n'] } });

test('legacy open fills missing times once; actual edits preserve the completed creation', () => {
  const clock = new NodeTimestamps(), old = graph(); clock.adopt(old, 1000);
  const filled = clock.capture(old, 1500);
  assert.equal(filled.n.createdAt, 1000); assert.equal(filled.n.updatedAt, 1000);
  const edited = clock.capture(graph('edited'), 2000);
  assert.equal(edited.n.createdAt, 1000); assert.equal(edited.n.updatedAt, 2000);
  assert.deepEqual(clock.capture(edited, 3000), edited);
});
test('new node creation is stable; text, geometry and body changes advance only its edit time', () => {
  const clock = new NodeTimestamps(); clock.adopt({ '@order': { value: [] } });
  const created = clock.capture(graph(), 1000);
  assert.equal(created.n.createdAt, 1000); assert.equal(created.n.updatedAt, 1000);
  const edited = clock.capture({ ...created, n: { ...created.n, text: 'changed', details: [{ text: 'body' }], x: 20 } }, 2000);
  assert.equal(edited.n.createdAt, 1000); assert.equal(edited.n.updatedAt, 2000);
  assert.equal(clock.capture({ ...edited, n: { ...edited.n, x: 25 } }, 1500).n.updatedAt, 2001, 'clock rollback never reverses edit time');
});
test('remote adoption and archive reload never stamp a local edit or change historical creation', () => {
  const server = { ...graph(), n: { ...graph().n, createdAt: 1000, updatedAt: 2000 } };
  const clock = new NodeTimestamps(); clock.adopt(server);
  assert.deepEqual(clock.capture(server, 9000), server);
  const roundtrip = stageToObjects(objectsToStage(server));
  const reopened = new NodeTimestamps(); reopened.adopt(roundtrip);
  assert.deepEqual(reopened.capture(roundtrip, 10000), server);
});
test('undo, redo and delete/restore preserve creation while recording the new edit action', () => {
  const clock = new NodeTimestamps(); const created = clock.capture(graph(), 1000);
  const edited = clock.capture({ ...created, n: { ...created.n, text: 'edited' } }, 2000);
  const undo = clock.project(edited, created, 3000); clock.adopt(undo);
  assert.equal(undo.n.createdAt, 1000); assert.equal(undo.n.updatedAt, 3000);
  const redo = clock.project(undo, edited, 4000); clock.adopt(redo);
  assert.equal(redo.n.updatedAt, 4000);
  const empty = { '@order': { value: [] } }; clock.adopt(empty);
  const restored = clock.project(empty, created, 5000);
  assert.equal(restored.n.createdAt, 1000); assert.equal(restored.n.updatedAt, 5000);
});
test('independent node and structural changes do not update untouched nodes', () => {
  const clock = new NodeTimestamps(); const initial = clock.capture({ ...graph(), m: { uuid: 'm', text: 'other' }, '@order': { value: ['n', 'm'] } }, 1000);
  const next = clock.capture({ ...initial, m: { ...initial.m, text: 'edited' }, '@order': { value: ['m', 'n'] } }, 2000);
  assert.deepEqual(next.n, initial.n); assert.equal(next.m.updatedAt, 2000);
});
test('nested path references do not propagate unrelated node edits into connected nodes', () => {
  const stage = [{ _: 'LineEdge', uuid: 'e', nodes: [{ _: 'TextNode', uuid: 'n', text: 'hello' }] }, { $: '/0/nodes/0' }];
  const clock = new NodeTimestamps(); const initial = clock.capture(stageToObjects(stage), 1000);
  const edited = clock.capture({ ...initial, n: { ...initial.n, text: 'changed' } }, 2000);
  assert.deepEqual(edited.e, initial.e); assert.equal(edited.n.updatedAt, 2000);
});
test('invalid and backwards archive times are rejected', () => {
  for (const createdAt of [-1, 0, true, 1.2, Infinity, 'date']) assert.throws(() => nodeTimes({ createdAt } as any));
  assert.throws(() => nodeTimes({ createdAt: 2000, updatedAt: 1000 }));
});
test('in-place nested property edits are detected without sharing the previous snapshot', () => {
  const clock = new NodeTimestamps();
  const source = { ...graph(), n: { ...graph().n, details: [{ text: 'old' }] } };
  clock.adopt(source, 1000);
  source.n.details[0].text = 'new';
  assert.equal(clock.capture(source, 2000).n.updatedAt, 2000);
});
test('completion priority covers null, node edit, file creation, current time and stored gallery', () => {
  const old = { ...graph(), n: { ...graph().n, createdAt: null, updatedAt: 2000 } };
  assert.equal(completeNodeTimes(old, 1000, 3000).n.createdAt, 2000);
  assert.equal(completeNodeTimes(graph(), 1000, 3000).n.createdAt, 1000);
  assert.equal(completeNodeTimes(graph(), undefined, 3000).n.createdAt, 3000);
  const gallery = { '@gallery:item:test': { objects: graph() } };
  const filled = completeNodeTimes(gallery, 1000, 3000);
  assert.equal(filled['@gallery:item:test'].objects.n.createdAt, 1000);
  assert.deepEqual(completeNodeTimes(filled, 4000, 5000), filled);
});
test('gallery store/take keeps node creation and does not stamp unrelated nodes', () => {
  const clock = new NodeTimestamps(), initial = clock.capture(graph(), 1000);
  const item = '00000000-0000-4000-8000-000000000001';
  const stored = clock.project(initial, changeGallery(initial, { action: 'store', groupId: 'todo', selectedIds: ['n'] }, item, 2000), 2000);
  clock.adopt(stored);
  assert.equal(stored['@gallery:item:' + item].objects.n.createdAt, 1000);
  const restored = clock.project(stored, changeGallery(stored, { action: 'take', itemId: item }), 3000);
  assert.equal(restored.n.createdAt, 1000); assert.equal(restored.n.updatedAt, 3000);
});
test('history ignores edit clocks while guarding authored content, creation and structural objects', () => {
  const old = { uuid: 'n', text: 'old', createdAt: 1000, updatedAt: 2000 };
  assert.ok(nodeHistoryMatches({ ...old, updatedAt: 3000 }, old));
  assert.ok(!nodeHistoryMatches({ ...old, text: 'other user' }, old));
  assert.ok(!nodeHistoryMatches({ ...old, createdAt: 1500 }, old));
  assert.ok(!nodeHistoryMatches({ value: ['a'] }, { value: ['b'] }));
});


test('a rebuilt node with the same values in another key order keeps its updatedAt', () => {
  const clock = new NodeTimestamps();
  const node = { uuid: 'n', text: 'A', collisionBox: { x: 1, y: 2 }, createdAt: 10, updatedAt: 20 };
  clock.adopt({ n: node }, 100);
  const reordered = { collisionBox: { y: 2, x: 1 }, text: 'A', uuid: 'n', createdAt: 10, updatedAt: 20 };
  assert.equal(clock.capture({ n: reordered }, 200).n.updatedAt, 20, 'double-click or selection without an edit is not an edit');
  assert.equal(clock.project({ n: node }, { n: reordered }, 300).n.updatedAt, 20);
  assert.ok(clock.capture({ n: { ...reordered, text: 'B' } }, 400).n.updatedAt >= 400, 'a real edit still bumps it');
});
