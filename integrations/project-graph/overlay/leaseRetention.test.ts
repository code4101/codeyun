import assert from 'node:assert/strict';
import test from 'node:test';
import { retainedLeaseIds } from './leaseRetention.ts';
import { referenceDetails } from '../../../frontend/src/plugins/modules/project-graph/documentRefs.ts';

test('selection alone keeps no lease, whatever the body kind', () => {
  const linked = { uuid: 'linked', details: referenceDetails('42') };
  const inline = { uuid: 'inline', details: [{ type: 'p', children: [{ text: '正文' }] }] };
  const blank = { uuid: 'blank', details: [] };
  assert.deepEqual(retainedLeaseIds([linked, inline, blank]), []);
});

test('an object whose title is being typed keeps its lease, with its group members', () => {
  const inline = { uuid: 'inline', isEditing: true, details: [{ type: 'p', children: [{ text: '正文' }] }] };
  assert.deepEqual(retainedLeaseIds([inline, { uuid: 'idle' }]), ['inline']);
  const member = { uuid: 'member' };
  const group = { uuid: 'group', isEditing: true, children: [member, member] };
  assert.deepEqual(retainedLeaseIds([group]), ['group', 'member']);
});
