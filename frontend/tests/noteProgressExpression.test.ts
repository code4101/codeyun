import assert from 'node:assert/strict';
import test from 'node:test';
import { parseNoteProgress, normalizeCompletionProgressExpr } from '../src/features/notes/noteProgress.ts';
import { migrateNoteProgressPreferences } from '../src/features/notes/migrateNoteProgressPreferences.ts';

test('stored text distinguishes intent markers from arithmetic zero', () => {
  assert.equal(normalizeCompletionProgressExpr('-0'), '-0');
  assert.equal(parseNoteProgress('').kind, 'note');
  assert.equal(parseNoteProgress('-0').kind, 'idea');
  assert.equal(parseNoteProgress('0').kind, 'todo');
  assert.deepEqual(parseNoteProgress('1-1'), { kind: 'ratio', ratio: 0, discarded: false });
});

test('discard is independent and only the terminal x is removed', () => {
  assert.deepEqual(parseNoteProgress('-60%x'), { kind: 'ratio', ratio: -0.6, discarded: true });
  assert.deepEqual(parseNoteProgress('-0x'), { kind: 'idea', ratio: null, discarded: true });
  assert.deepEqual(parseNoteProgress('x'), { kind: 'note', ratio: null, discarded: true });
  assert.equal(parseNoteProgress('2x3').kind, 'invalid');
  assert.equal(parseNoteProgress('2xx').kind, 'invalid');
  assert.equal(parseNoteProgress('(150+50)%').ratio, 2);
  assert.equal(parseNoteProgress('250%').ratio, 2.5);
});

test('one-time preference upgrade remaps old filters without touching other settings', () => {
  assert.deepEqual(migrateNoteProgressPreferences({ rules: [
    { matcher: { field: 'node_status', op: 'in', values: ['todo', 'delete'] } },
    { matcher: { field: 'note_form', op: 'eq', value: 'note' } },
  ], scope: { lifecycleStage: 'doing', titleKeyword: 'A' } }), {
    rules: [
      { matcher: { field: 'progress_state', op: 'in', values: ['idea', 'discarded'] } },
      { matcher: { field: 'note_form', op: 'eq', value: 'note' } },
    ], scope: { progressState: 'todo', titleKeyword: 'A' },
  });
});
