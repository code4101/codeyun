import assert from 'node:assert/strict';
import test from 'node:test';
import { formatNoteProgress, parseNoteProgress, normalizeCompletionProgressExpr } from '../src/features/notes/noteProgress.ts';
import { migrateNoteProgressPreferences } from '../src/features/notes/migrateNoteProgressPreferences.ts';

test('stored text distinguishes intent markers from arithmetic zero', () => {
  assert.equal(normalizeCompletionProgressExpr('-0'), '-0');
  assert.equal(parseNoteProgress('').kind, 'note');
  assert.equal(parseNoteProgress('-0').kind, 'idea');
  assert.equal(parseNoteProgress('0').kind, 'todo');
  assert.deepEqual(parseNoteProgress('1-1'), { kind: 'ratio', ratio: 0, discarded: false });
});

test('Chinese presets and aliases display identically, and ratios only round for display', () => {
  for (const [expr, label] of [['', '笔记'], ['笔记', '笔记'], ['-0', '想法'], ['想法', '想法'], ['0', '待办'], ['待办', '待办']]) {
    assert.equal(formatNoteProgress(expr), label);
  }
  assert.deepEqual(parseNoteProgress('待办x'), { kind: 'todo', ratio: null, discarded: true });
  assert.equal(formatNoteProgress('4/178'), '2%');
  assert.equal(formatNoteProgress('-5/178x'), '-3%');
  assert.equal(formatNoteProgress('-0%'), '0%');
  assert.equal(parseNoteProgress('4/178').ratio, 4 / 178);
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
