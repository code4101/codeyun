import assert from 'node:assert/strict';
import test from 'node:test';
import { createCalendarDayComparator, defaultCalendarDaySort, normalizeCalendarDaySort } from '../src/standard/notes/center/calendarDaySort.ts';

const notes = [
  { id: 'late', start_at: 30, weight: 2 },
  { id: 'untimed', created_at: 10, weight: 0 },
  { id: 'early', start_at: 20, weight: 2 },
  { id: 'same-time', start_at: 20, weight: 1 },
];

test('daily sorting defaults to weight first but supports chronological order alone', () => {
  const ordered = (rules = defaultCalendarDaySort()) => notes.toSorted(createCalendarDayComparator(rules)).map(note => note.id);
  assert.deepEqual(ordered(), ['early', 'late', 'same-time', 'untimed']);
  assert.deepEqual(ordered([{ field: 'time', direction: 'asc' }]), ['untimed', 'early', 'same-time', 'late']);
  assert.deepEqual(ordered([{ field: 'time', direction: 'desc' }, { field: 'weight', direction: 'asc' }]),
    ['late', 'same-time', 'early', 'untimed']);
});

test('restores only valid unique sorting fields in saved priority order', () => {
  assert.deepEqual(normalizeCalendarDaySort([
    { field: 'time', direction: 'desc' },
    { field: 'time', direction: 'asc' },
    { field: 'weight', direction: 'asc' },
    { field: 'unknown', direction: 'asc' },
  ]), [{ field: 'time', direction: 'desc' }, { field: 'weight', direction: 'asc' }]);
  assert.deepEqual(normalizeCalendarDaySort([{ field: 'weight', direction: 'invalid' }]), defaultCalendarDaySort());
});
