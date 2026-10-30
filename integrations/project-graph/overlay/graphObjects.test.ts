import { test } from 'node:test';
import assert from 'node:assert/strict';
import { differences, changed, rebaseLocal, stageToObjects, objectsToStage } from './graphObjects.ts';

test('concurrent insertions preserve both objects and converge on server order', () => {
  const base = { a: { uuid: 'a' }, '@order': { value: ['a'] } };
  const local = { ...base, b: { uuid: 'b' }, '@order': { value: ['a', 'b'] } };
  const remote = { ...base, c: { uuid: 'c' }, '@order': { value: ['a', 'c'] } };
  const merged = changed(remote, rebaseLocal(base, differences(base, local), remote));
  assert.deepEqual(merged['@order'].value, ['a', 'c', 'b']);
  assert.ok(merged.b && merged.c);
});
test('content conflict is never hidden by structural rebasing', () => {
  const base = { a: { uuid: 'a', text: 'old' }, '@order': { value: ['a'] } };
  const local = { ...base, a: { uuid: 'a', text: 'local' } };
  const remote = { ...base, a: { uuid: 'a', text: 'remote' } };
  assert.throws(() => rebaseLocal(base, differences(base, local), remote));
});
test('nested first appearance survives stable object conversion', () => {
  const stage = [{ _: 'LineEdge', uuid: 'e', associationList: [{ _: 'TextNode', uuid: 'n' }] }, { $: '/0/associationList/0' }];
  const objects = stageToObjects(stage);
  assert.deepEqual(objects['@order'].value, ['e', 'n']);
  assert.deepEqual(stageToObjects(objectsToStage(objects)), objects);
});

test('concurrent edits of different fields of one node merge; the same field changed differently names it', () => {
  const node = { uuid: 'n', text: 'a', location: [0, 0], color: [0, 0, 0, 0] };
  const base = { n: node }, remote = { n: { ...node, location: [5, 5] } };
  const merged = changed(remote, rebaseLocal(base, differences(base, { n: { ...node, text: 'b' } }), remote));
  assert.deepEqual(merged.n, { ...node, text: 'b', location: [5, 5] });
  assert.deepEqual(rebaseLocal(base, differences(base, { n: { ...node, location: [5, 5] } }), remote), [], 'same value on both sides');
  assert.throws(() => rebaseLocal(base, differences(base, { n: { ...node, location: [9, 9] } }), remote), /字段 location/);
  assert.throws(() => rebaseLocal(base, differences(base, { n: { ...node, text: 'b' } }), {}), /一方删除、另一方修改/);
});


test('concurrent timestamp bumps never conflict: a remote document link and a local touch both land', () => {
  const node = { uuid: 'n', text: 'a', details: [], updatedAt: 10, createdAt: 5 };
  const base = { n: node }, remote = { n: { ...node, details: [{ type: 'ref' }], updatedAt: 30 } };
  const merged = changed(remote, rebaseLocal(base, differences(base, { n: { ...node, updatedAt: 20 } }), remote));
  assert.deepEqual(merged.n, { ...node, details: [{ type: 'ref' }], updatedAt: 30 });
});
