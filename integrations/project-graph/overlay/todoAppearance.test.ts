import assert from 'node:assert/strict';
import test from 'node:test';
import { todoAppearance } from './todoAppearance.ts';

test('todo nodes fade by status; others are unchanged', () => {
  assert.deepEqual(todoAppearance({ todo: { status: 'todo' } }), { alpha: 0.35 });
  assert.deepEqual(todoAppearance({ todo: { status: 'doing' } }), { alpha: 0.35 });
  assert.deepEqual(todoAppearance({ todo: { status: 'paused' } }), { alpha: 0.6, filter: 'grayscale(1)' });
  assert.equal(todoAppearance({ todo: { status: 'done' } }), null);
  assert.equal(todoAppearance({}), null);
  assert.equal(todoAppearance({ todo: null }), null);
});
