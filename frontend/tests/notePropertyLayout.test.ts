import assert from 'node:assert/strict';
import { test } from 'node:test';
import { notePropertyColumns } from '../src/features/notes/notePropertyLayout.ts';

test('four fields use one row as soon as their actual widths fit', () => {
  const fields = [94,94,94,58];
  assert.equal(notePropertyColumns(fields,460,12),4);
  assert.equal(notePropertyColumns(fields,376,12),4);
  assert.equal(notePropertyColumns(fields,375,12),2);
  assert.equal(notePropertyColumns(fields,200,12),2);
  assert.equal(notePropertyColumns(fields,199,12),1);
});
test('editing a longer expression and hiding progress recompute intrinsic requirements', () => {
  assert.equal(notePropertyColumns([94,94,94,130],400,12),2);
  assert.equal(notePropertyColumns([94,94,94],306,12),3);
  assert.equal(notePropertyColumns([94,94,94],305,12),2);
  assert.equal(notePropertyColumns([],100,12),1);
});
