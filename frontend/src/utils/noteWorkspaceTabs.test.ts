import assert from 'node:assert/strict';
import { test } from 'node:test';
import { getPresetNoteView, NOTE_VIEW_CATALOG, noteWorkspaceOwner, restoreNoteWorkspaceTabs } from './noteWorkspaceTabs.ts';

test('workspace ownership is stable before and after the profile loads', () => {
  const token = `e30.${Buffer.from(JSON.stringify({ sub: '42' })).toString('base64url')}.signature`;
  assert.equal(noteWorkspaceOwner(undefined, token), '42');
  assert.equal(noteWorkspaceOwner(42, token), '42');
  assert.equal(noteWorkspaceOwner(undefined, 'invalid'), 'local');
});

test('a fresh workspace opens one starter view, not the whole available catalog', () => {
  assert.equal(NOTE_VIEW_CATALOG.length, 4);
  assert.deepEqual(restoreNoteWorkspaceTabs(null).tabs.map(tab => tab.id), ['calendar']);
  assert.deepEqual(restoreNoteWorkspaceTabs(null, 'timeline').tabs.map(tab => tab.id), ['timeline']);
  const first = getPresetNoteView('calendar')!;
  first.label = 'changed';
  assert.equal(getPresetNoteView('calendar')?.label, '日历');
});

test('closing all tabs survives reload without resurrecting a preset view', () => {
  assert.deepEqual(restoreNoteWorkspaceTabs({ version: 1, tabs: [], activeTabId: '' }), { tabs: [], activeTabId: '' });
});

test('opened tabs retain order, activity and graph context; every main tab can close', () => {
  const restored = restoreNoteWorkspaceTabs({ version: 1, activeTabId: 'node-graph', tabs: [
    { ...getPresetNoteView('list'), closable: false },
    { id: 'node-graph', label: '主题图', type: 'planet', data: { noteId: '123', mode: 'satellite' }, closable: false },
    getPresetNoteView('calendar'),
  ] });
  assert.deepEqual(restored.tabs.map(tab => tab.id), ['list', 'node-graph', 'calendar']);
  assert.equal(restored.activeTabId, 'node-graph');
  assert.ok(restored.tabs.every(tab => tab.closable));
  assert.deepEqual(restored.tabs[1]?.data, { noteId: '123', mode: 'satellite' });
});

test('invalid and duplicate saved tabs cannot create orphaned active views', () => {
  const restored = restoreNoteWorkspaceTabs({ version: 1, activeTabId: 'missing', tabs: [
    null, { id: 'unknown', type: 'other' }, getPresetNoteView('list'), getPresetNoteView('list'),
  ] });
  assert.deepEqual(restored.tabs.map(tab => tab.id), ['list']);
  assert.equal(restored.activeTabId, 'list');
});
