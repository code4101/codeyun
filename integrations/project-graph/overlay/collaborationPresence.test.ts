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
