import assert from 'node:assert/strict';
import test from 'node:test';
import { getCalendarWeightStyleLevel, normalizeCalendarWeightStyleStarts } from '../src/standard/notes/center/calendarWeightStyle.ts';

test('annual weight emphasis starts one level higher than monthly emphasis', () => {
  const starts = normalizeCalendarWeightStyleStarts();
  const weights = [0, 1, 2, 3];
  assert.deepEqual(weights.map(weight => getCalendarWeightStyleLevel(weight, starts.month)), [0, 1, 2, 3]);
  assert.deepEqual(weights.map(weight => getCalendarWeightStyleLevel(weight, starts.year)), [0, 0, 1, 2]);
});

test('individual view overrides preserve other defaults and reject invalid values', () => {
  const starts = normalizeCalendarWeightStyleStarts({ month: 2, year: 0, volume: -1, era: 2.5 });
  assert.deepEqual(starts, { month: 2, year: 0, volume: 2, era: 3 });
  assert.equal(getCalendarWeightStyleLevel(3, starts.month), 1);
  assert.equal(getCalendarWeightStyleLevel(-1, starts.year), 0);
});
