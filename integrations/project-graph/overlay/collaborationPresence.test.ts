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
