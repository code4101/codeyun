import assert from 'node:assert/strict';
import test from 'node:test';
import { adoptExtras, withExtras, type ExtraStore } from './nodeExtras.ts';

const todo = { status: 'todo', device: 'mf', nextTime: '2026-10-30T22:00:00+08:00', window: { start: '22:00', end: '02:00' }, priority: 1 };

test('a web edit, a native undo that drops unknown fields and a save keep the todo', () => {
  const store: ExtraStore = new Map(), stage = [{ uuid: 'a' }, { uuid: 'b' }];
  adoptExtras(store, stage, { a: { uuid: 'a', text: 'A', todo }, b: { uuid: 'b', text: 'B' } });
  assert.deepEqual((stage[0] as any).todo, todo, 'mirrored onto the entity for native saves');
  // The upstream serializer/undo returns nodes without the field.
  const captured = withExtras(store, { a: { uuid: 'a', text: 'A edited' }, b: { uuid: 'b', text: 'B' }, '@order': { value: ['a', 'b'] } });
  assert.deepEqual(captured.a, { uuid: 'a', text: 'A edited', todo });
  assert.equal('todo' in captured.b, false);
  assert.deepEqual(captured['@order'], { value: ['a', 'b'] });
});

test('remote objects define the extras; a deleted node takes its todo along', () => {
  const store: ExtraStore = new Map(), stage = [{ uuid: 'a' }];
  adoptExtras(store, stage, { a: { uuid: 'a', todo } });
  adoptExtras(store, stage, { a: { uuid: 'a', todo: { ...todo, status: 'done' } } });
  assert.equal(withExtras(store, { a: { uuid: 'a' } }).a.todo.status, 'done');
  adoptExtras(store, stage, { a: { uuid: 'a' } });
  assert.equal('todo' in withExtras(store, { a: { uuid: 'a' } }).a, false, 'a remote clear wins');
  adoptExtras(store, [], {});
  assert.deepEqual(withExtras(store, { '@order': { value: [] } }), { '@order': { value: [] } }, 'deleted nodes are not captured');
});

test('a native save (serializer without the field) gets the todo injected back into stage.msgpack', async () => {
  const { injectExtras } = await import('./nodeExtras.ts');
  const serialized = [{ _: 'TextNode', uuid: 'a', text: 'A edited' }, { _: 'TextNode', uuid: 'b', text: 'B' }, { _: 'LineEdge', uuid: 'e' }];
  const store: ExtraStore = new Map(), stage = [{ uuid: 'a' }, { uuid: 'b' }];
  adoptExtras(store, stage, { a: { uuid: 'a', todo } });            // loaded from the PRG bytes
  const captured = withExtras(store, { a: { uuid: 'a', text: 'A edited' }, b: { uuid: 'b', text: 'B' } });
  const written = injectExtras(serialized, captured);
  assert.deepEqual(written[0], { _: 'TextNode', uuid: 'a', text: 'A edited', todo });
  assert.equal('todo' in written[1], false);
  assert.equal(injectExtras(written, captured), written, 'idempotent: no rewrite when already present');
});
