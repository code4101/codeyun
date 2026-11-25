import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createRenderer, h, nextTick, ref } from 'vue';
import { provideNoteDetailsWorkspace, useNoteDetailsSource } from './noteDetailsWorkspace.ts';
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
  const renderer = createRenderer<object, object>({
    patchProp() {}, insert() {}, remove() {}, createElement: () => ({}), createText: () => ({}), createComment: () => ({}),
    setText() {}, setElementText() {}, parentNode: () => null, nextSibling: () => null,
  });
  const selected = ref(''), visible = ref(initiallyOpen), ready = ref(!lazy), active = ref('calendar');
  const requests: boolean[] = [];
  const storage = { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value); } };
  const View = { setup() { useNoteDetailsSource('calendar', { noteId: selected }); return () => null; } };
  const app = renderer.createApp({ setup() {
    provideNoteDetailsWorkspace(active, open => { visible.value = open; requests.push(open); }, { storageKey: key, storage });
    return () => h('main', ready.value ? [h(View)] : []);
  } });
  app.mount({});
  return { selected, visible, ready, active, requests, unmount: () => app.unmount() };
}

test('refresh restores selection after lazy registration without overriding saved open or closed Tool', async () => {
  const values = new Map([['owner-2', JSON.stringify({ calendar: 'saved-note' })]]);
  for (const open of [true, false]) {
    const app = mountPreferences(values, 'owner-2', open, true);
    try {
      await nextTick();
      assert.equal(app.visible.value, open);
      app.ready.value = true; await nextTick();
      assert.equal(app.selected.value, 'saved-note');
      assert.equal(app.visible.value, open);
      assert.deepEqual(app.requests, []);
    } finally { app.unmount(); }
  }
});

test('selection persists across remounts, stays account-scoped, and clearing content keeps Tool open', async () => {
  const values = new Map<string, string>();
  const first = mountPreferences(values, 'owner-2', false);
  first.selected.value = 'chosen-note';
  assert.equal(first.visible.value, true);
  first.unmount();
  const restored = mountPreferences(values, 'owner-2', true);
  const other = mountPreferences(values, 'owner-3', false);
  try {
    assert.equal(restored.selected.value, 'chosen-note');
    assert.equal(other.selected.value, '');
    restored.selected.value = '';
    assert.equal(restored.visible.value, true);
    assert.equal(JSON.parse(values.get('owner-2')!).calendar, '');
  } finally { restored.unmount(); other.unmount(); }
  const empty = mountPreferences(values, 'owner-2', true);
  try {
    await nextTick();
    assert.equal(empty.selected.value, '');
    assert.equal(empty.visible.value, true);
    assert.deepEqual(empty.requests, []);
  } finally { empty.unmount(); }
});

test('an explicitly activated lazy view may open its saved selection; malformed storage is harmless', async () => {
  const values = new Map([['owner-2', JSON.stringify({ calendar: 'saved-note' })], ['bad', '{invalid']]);
  const app = mountPreferences(values, 'owner-2', false, true);
  const bad = mountPreferences(values, 'bad', true);
  try {
    app.active.value = 'other'; app.active.value = 'calendar';
    assert.equal(app.visible.value, false);
    app.ready.value = true; await nextTick();
    assert.equal(app.visible.value, true);
    assert.deepEqual(app.requests, [true]);
    assert.equal(bad.selected.value, '');
    assert.equal(bad.visible.value, true);
  } finally { app.unmount(); bad.unmount(); }
});

test('one body tool follows the active view; hidden views cannot reopen or replace it', async () => {
  const renderer = createRenderer<object, object>({
    patchProp() {}, insert() {}, remove() {}, createElement: () => ({}), createText: () => ({}), createComment: () => ({}),
    setText() {}, setElementText() {}, parentNode: () => null, nextSibling: () => null,
  });
  const active = ref('calendar');
  const selected = { calendar: ref(''), star: ref('') };
  let opened = false;
  let body!: ReturnType<typeof provideNoteDetailsWorkspace>;
  const tools: Record<string, ReturnType<typeof useNoteDetailsSource>> = {};
  const calls: string[] = [];
  const View = (id: keyof typeof selected) => ({ setup() {
    tools[id] = useNoteDetailsSource(id, { noteId: selected[id], remove: () => calls.push(id) });
    return () => null;
  } });
  const calendar = View('calendar'), star = View('star');
  const app = renderer.createApp({ setup() {
    body = provideNoteDetailsWorkspace(active, open => { opened = open; });
    return () => h('main', [h(calendar), h(star)]);
  } });
  app.mount({});
  try {
    await nextTick();
    assert.equal(opened, false);
    selected.calendar.value = 'calendar-note';
    await nextTick();
    assert.equal(opened, true);
    assert.equal(body.value.noteId, 'calendar-note');
    const outgoingRemove = body.value.source?.remove;
    opened = false; // User closes the tool using its standard panel controls.
    selected.star.value = 'star-note'; tools.star!.open();
    await nextTick();
    assert.equal(opened, false);
    assert.equal(body.value.noteId, 'calendar-note');
    tools.calendar!.open();
    assert.equal(opened, true); // Repeat-clicking the same note reopens it.
    active.value = 'star'; await nextTick();
    assert.equal(body.value.noteId, 'star-note');
    outgoingRemove?.('calendar-note'); // An outgoing editor may finish saving later.
    body.value.source?.remove?.('star-note');
    assert.deepEqual(calls, ['calendar', 'star']);
    selected.star.value = ''; await nextTick();
    assert.equal(opened, true); // Empty content does not override the user's Tool preference.
    active.value = 'calendar'; await nextTick();
    assert.equal(opened, true);
    assert.equal(body.value.noteId, 'calendar-note');
  } finally { app.unmount(); }
  assert.equal(body.value.source, undefined);
});
