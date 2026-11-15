import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createRenderer, h, nextTick, ref } from 'vue';
import { provideNoteDetailsWorkspace, useNoteDetailsSource } from './noteDetailsWorkspace.ts';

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
    assert.equal(body.value?.noteId.value, 'calendar-note');
    const outgoingRemove = body.value?.remove;
    opened = false; // User closes the tool using its standard panel controls.
    selected.star.value = 'star-note'; tools.star!.open();
    await nextTick();
    assert.equal(opened, false);
    assert.equal(body.value?.noteId.value, 'calendar-note');
    tools.calendar!.open();
    assert.equal(opened, true); // Repeat-clicking the same note reopens it.
    active.value = 'star'; await nextTick();
    assert.equal(body.value?.noteId.value, 'star-note');
    outgoingRemove?.('calendar-note'); // An outgoing editor may finish saving later.
    body.value?.remove?.('star-note');
    assert.deepEqual(calls, ['calendar', 'star']);
    selected.star.value = ''; await nextTick();
    assert.equal(opened, false);
    active.value = 'calendar'; await nextTick();
    assert.equal(opened, true);
    assert.equal(body.value?.noteId.value, 'calendar-note');
  } finally { app.unmount(); }
  assert.equal(body.value, undefined);
});
