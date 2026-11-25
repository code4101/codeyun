import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createNoteDetailsState, createNoteSelection } from './noteDetailsState.ts';

test('a native view opens the active tool once and keeps the outgoing callbacks scoped', () => {
  const state = createNoteDetailsState();
  const calendar = createNoteSelection(), timeline = createNoteSelection();
  const requests: Array<boolean | undefined> = [];
  const removed: string[] = [];
  state.onOpen(exclusive => requests.push(exclusive));
  state.activate('calendar', false);
  state.register('calendar', { ...calendar, remove: id => removed.push(`calendar:${id}`) });
  state.register('timeline', timeline);
  state.select('timeline', 'ignored');
  state.select('calendar', 'first');
  const outgoing = state.getSnapshot();
  state.activate('timeline');
  state.select('timeline', 'second', true);
  assert.equal(state.getSnapshot().noteId, 'second');
  outgoing.source?.remove?.(outgoing.noteId);
  assert.deepEqual(removed, ['calendar:first']);
  assert.deepEqual(requests, [true, false]);
});

function mountPreferences(values: Map<string, string>, key: string, initiallyOpen: boolean, lazy = false) {
  const storage = {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
  };
  const state = createNoteDetailsState({ storageKey: key, storage });
  const selected = createNoteSelection();
  const requests: boolean[] = [];
  let visible = initiallyOpen;
  let unregister: (() => void) | undefined;
  const removeOpenListener = state.onOpen(() => { visible = true; requests.push(true); });
  state.activate('calendar', false);
  const register = () => { unregister ??= state.register('calendar', selected); };
  if (!lazy) register();
  return {
    selected, state, requests, register,
    isVisible: () => visible,
    unmount() { unregister?.(); removeOpenListener(); },
  };
}

test('refresh restores selection after lazy registration without changing the dock preference', () => {
  const values = new Map([['owner-2', JSON.stringify({ calendar: 'saved-note' })]]);
  for (const open of [true, false]) {
    const app = mountPreferences(values, 'owner-2', open, true);
    try {
      assert.equal(app.isVisible(), open);
      app.register();
      assert.equal(app.selected.getNoteId(), 'saved-note');
      assert.equal(app.isVisible(), open);
      assert.deepEqual(app.requests, []);
    } finally { app.unmount(); }
  }
});

test('selection survives remounts and stays account-scoped; clearing it keeps the dock open', () => {
  const values = new Map<string, string>();
  const first = mountPreferences(values, 'owner-2', false);
  first.selected.setNoteId('chosen-note');
  assert.equal(first.isVisible(), true);
  first.unmount();
  const restored = mountPreferences(values, 'owner-2', true);
  const other = mountPreferences(values, 'owner-3', false);
  try {
    assert.equal(restored.selected.getNoteId(), 'chosen-note');
    assert.equal(other.selected.getNoteId(), '');
    restored.selected.setNoteId('');
    assert.equal(restored.isVisible(), true);
    assert.equal(JSON.parse(values.get('owner-2')!).calendar, '');
  } finally { restored.unmount(); other.unmount(); }
  const empty = mountPreferences(values, 'owner-2', true);
  try {
    assert.equal(empty.selected.getNoteId(), '');
    assert.equal(empty.isVisible(), true);
    assert.deepEqual(empty.requests, []);
  } finally { empty.unmount(); }
});

test('an explicitly activated lazy view can open its saved selection', () => {
  const values = new Map([['owner-2', JSON.stringify({ calendar: 'saved-note' })], ['bad', '{invalid']]);
  const app = mountPreferences(values, 'owner-2', false, true);
  const bad = mountPreferences(values, 'bad', true);
  try {
    app.state.activate('other');
    app.state.activate('calendar');
    assert.equal(app.isVisible(), false);
    app.register();
    assert.equal(app.isVisible(), true);
    assert.deepEqual(app.requests, [true]);
    assert.equal(bad.selected.getNoteId(), '');
    assert.equal(bad.isVisible(), true);
  } finally { app.unmount(); bad.unmount(); }
});

test('hidden views cannot reopen or replace the active body tool', () => {
  const state = createNoteDetailsState();
  const calendar = createNoteSelection(), star = createNoteSelection();
  let opened = false;
  const calls: string[] = [];
  const unsubscribe = state.onOpen(() => { opened = true; });
  state.activate('calendar', false);
  const removeCalendar = state.register('calendar', { ...calendar, remove: () => calls.push('calendar') });
  const removeStar = state.register('star', { ...star, remove: () => calls.push('star') });
  try {
    assert.equal(opened, false);
    calendar.setNoteId('calendar-note');
    assert.equal(opened, true);
    assert.equal(state.getSnapshot().noteId, 'calendar-note');
    const outgoingRemove = state.getSnapshot().source?.remove;
    opened = false;
    star.setNoteId('star-note');
    state.open('star');
    assert.equal(opened, false);
    assert.equal(state.getSnapshot().noteId, 'calendar-note');
    state.open('calendar');
    assert.equal(opened, true);
    state.activate('star');
    assert.equal(state.getSnapshot().noteId, 'star-note');
    outgoingRemove?.('calendar-note');
    state.getSnapshot().source?.remove?.('star-note');
    assert.deepEqual(calls, ['calendar', 'star']);
    star.setNoteId('');
    assert.equal(opened, true);
    state.activate('calendar');
    assert.equal(state.getSnapshot().noteId, 'calendar-note');
  } finally { removeCalendar(); removeStar(); unsubscribe(); }
  assert.equal(state.getSnapshot().source, undefined);
});
