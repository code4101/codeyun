import assert from 'node:assert/strict';
import test from 'node:test';
import { retainedLeaseIds } from './leaseRetention.ts';
import { referenceDetails } from '../../../frontend/src/plugins/modules/project-graph/documentRefs.ts';

test('a selected node with an independent document does not keep its lease', () => {
  const linked = { uuid: 'linked', details: referenceDetails('42') };
  const inline = { uuid: 'inline', details: [{ type: 'p', children: [{ text: '正文' }] }] };
  const blank = { uuid: 'blank', details: [] };
  assert.deepEqual(retainedLeaseIds([linked, inline, blank]), ['inline', 'blank']);
});

test('group members are still visited, each by its own body', () => {
  const member = { uuid: 'member', details: referenceDetails('7') };
  const other = { uuid: 'other', details: [] };
  const group = { uuid: 'group', details: [], children: [member, other, member] };
  assert.deepEqual(retainedLeaseIds([group]), ['group', 'other']);
});
