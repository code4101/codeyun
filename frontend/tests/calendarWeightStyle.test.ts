import assert from 'node:assert/strict';
import test from 'node:test';
import { getCalendarWeightStyleLevel, getCalendarWeightVisual, normalizeCalendarWeightStyleStarts } from '../src/standard/notes/center/calendarWeightStyle.ts';

test('annual weight emphasis starts one level higher than monthly emphasis', () => {
  const starts = normalizeCalendarWeightStyleStarts();
  const weights = [0, 1, 2, 3];
  assert.deepEqual(weights.map(weight => getCalendarWeightStyleLevel(weight, starts.month)), [0, 1, 2, 3]);
  assert.deepEqual(weights.map(weight => getCalendarWeightStyleLevel(weight, starts.year)), [-1, 0, 1, 2]);
  assert.deepEqual(Object.values(starts).map(start => getCalendarWeightStyleLevel(3, start)), [3, 2, 1, 0]);
});

test('individual view overrides preserve other defaults and reject invalid values', () => {
  const starts = normalizeCalendarWeightStyleStarts({ month: 2, year: 0, volume: -1, era: 2.5 });
  assert.deepEqual(starts, { month: 2, year: 0, volume: 2, era: 3 });
  assert.equal(getCalendarWeightStyleLevel(3, starts.month), 1);
  assert.equal(getCalendarWeightStyleLevel(-10, starts.year), -1);
});

test('category outline is independent of title and fill at every display weight', () => {
  const category = '#145A32';
  const styles = [-1, 0, 1, 2, 3, 4, 5].map(weight => getCalendarWeightVisual(weight, category));
  assert.ok(styles.every(style => style.progressColor === category));
  assert.equal(styles[0]!.color, '#70757e');
  assert.equal(styles[1]!.color, category);
  assert.deepEqual(styles.map(style => style.fontWeight), [400, 400, 700, 400, 700, 700, 700]);
  assert.deepEqual(styles.slice(0, 3).map(style => style.backgroundColor), Array(3).fill('transparent'));
  assert.ok(styles.slice(3).every(style => style.backgroundColor === '#3E7857'));
  assert.ok(styles[4]!.fontSize < styles[5]!.fontSize && styles[5]!.fontSize < styles[6]!.fontSize);
  assert.equal(getCalendarWeightVisual(0).color, '#000000');
  assert.equal(getCalendarWeightVisual(3).progressColor, '#000000');
});
