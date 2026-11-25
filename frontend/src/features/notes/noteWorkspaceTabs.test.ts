import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createNoteWorkspaceState, getPresetNoteView, NOTE_VIEW_CATALOG, noteWorkspaceOwner, restoreNoteWorkspaceTabs } from './noteWorkspaceTabs.ts';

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

test('workspace publishes one complete transition per command and restores the exact open order', () => {
  const saved = new Map<string, string>();
  const storage = {
    getItem: (key: string) => saved.get(key) ?? null,
    setItem: (key: string, value: string) => { saved.set(key, value); },
  };
  const workspace = createNoteWorkspaceState(storage);
  workspace.restore('one', 'timeline');
  const observed: Array<[string[], string, string | undefined]> = [];
  const stop = workspace.subscribe(closed => {
    const { tabs, activeTabId } = workspace.getSnapshot();
    observed.push([tabs.map(tab => tab.id), activeTabId, closed]);
  });
  workspace.activate('list');
  workspace.activate('unknown');
  workspace.activate('list');
  workspace.move('list', 'timeline');
  workspace.close('list');
  assert.deepEqual(observed, [
    [['timeline', 'list'], 'list', undefined],
    [['list', 'timeline'], 'list', undefined],
    [['timeline'], 'timeline', 'list'],
  ]);
  stop();
  const restored = createNoteWorkspaceState(storage);
  restored.restore('one');
  assert.deepEqual(restored.getSnapshot(), workspace.getSnapshot());
  workspace.close('timeline');
  assert.equal(observed.length, 3);
  const empty = createNoteWorkspaceState(storage);
  empty.restore('one');
  assert.deepEqual(empty.getSnapshot(), { tabs: [], activeTabId: '' });
  empty.restore('another', 'calendar');
  assert.equal(empty.getSnapshot().activeTabId, 'calendar');
});

test('reopening an existing graph replaces its data without mutating older snapshots', () => {
  const workspace = createNoteWorkspaceState();
  const graph = { id: 'graph', type: 'planet' as const, label: '节点图', closable: true };
  workspace.open({ ...graph, data: { noteId: '123', mode: 'planetary' } });
  const original = workspace.getSnapshot();
  workspace.open({ ...graph, data: { noteId: '456', mode: 'satellite' } });
  assert.equal(original.tabs[1]?.data?.noteId, '123');
  assert.deepEqual(workspace.getSnapshot().tabs[1]?.data, { noteId: '456', mode: 'satellite' });
  assert.equal(workspace.getSnapshot().tabs.length, 2);
});
