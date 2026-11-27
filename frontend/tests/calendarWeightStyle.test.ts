import assert from 'node:assert/strict';
import test from 'node:test';
import { getCalendarWeightStyleLevel, getCalendarWeightVisual, normalizeCalendarWeightStyleStarts, resolveAnchorCategoryColor } from '../src/standard/notes/center/calendarWeightStyle.ts';
import { deriveAnchorColorTriple } from '../src/features/color-tools/noteAnchorColor.ts';

test('annual weight emphasis starts one level higher than monthly emphasis', () => {
  const starts = normalizeCalendarWeightStyleStarts();
  const weights = [0, 1, 2, 3];
  assert.deepEqual(weights.map(weight => getCalendarWeightStyleLevel(weight, starts.month)), [0, 1, 2, 3]);
  assert.deepEqual(weights.map(weight => getCalendarWeightStyleLevel(weight, starts.year)), [-1, 0, 1, 2]);
  assert.deepEqual(Object.values(starts).map(start => getCalendarWeightStyleLevel(3, start)), [3, 2, 1, 0]);
});

test('near-neutral anchor scores get distinct stable hues without tinting ordinary notes', () => {
  const a = deriveAnchorColorTriple('#808080', 'anchor:first');
  const b = deriveAnchorColorTriple('#808080', 'anchor:second');
  assert.notEqual(a.c0, b.c0);
  assert.notEqual(a.c2, b.c2);
  assert.deepEqual(deriveAnchorColorTriple('#808080', 'anchor:first'), a);
  assert.equal(deriveAnchorColorTriple('#1A1A33', 'anchor:old-gray').c0, '#262673');
  assert.equal(resolveAnchorCategoryColor(0, null, a.c0, 'anchor:first').foreground, '#111827');
  assert.equal(resolveAnchorCategoryColor(-1, null, a.c0, 'anchor:first').foreground, '#70757e');
  assert.equal(resolveAnchorCategoryColor(1, null, a.c0, 'anchor:first').foreground,
    deriveAnchorColorTriple(a.c0, 'anchor:first').c1);
});

test('individual view overrides preserve other defaults and reject invalid values', () => {
  const starts = normalizeCalendarWeightStyleStarts({ month: 2, year: 0, volume: -1, era: 2.5 });
  assert.deepEqual(starts, { month: 2, year: 0, volume: 2, era: 3 });
  assert.equal(getCalendarWeightStyleLevel(3, starts.month), 1);
  assert.equal(getCalendarWeightStyleLevel(-10, starts.year), -1);
});

test('anchor and child use the current category palette even when stored RGB disagrees', () => {
  const key = 'anchor:lingnet';
  const paletteColor = '#442EB8';
  const triple = deriveAnchorColorTriple(paletteColor, key);
  const stale = [['__anchor_rgb', 'dict', { r: 200, g: 30, b: 30 }]];
  const anchor = getCalendarWeightVisual(2, paletteColor, 2, stale, key);
  assert.deepEqual([anchor.color, anchor.backgroundColor], [triple.c0, triple.c2]);
  for (const fields of [null, stale]) {
    const child = getCalendarWeightVisual(1, paletteColor, 1, fields, key);
    assert.deepEqual([child.color, child.progressColor, child.backgroundColor], [triple.c1, triple.c1, 'transparent']);
  }
  assert.equal(getCalendarWeightVisual(1, undefined, 1, stale).color, '#111827');
  assert.equal(getCalendarWeightVisual(2, undefined, 2, null).backgroundColor, 'transparent');
});

test('category outline is independent of title and fill at every display weight', () => {
  const category = '#145A32';
  const styles = [-1, 0, 1, 2, 3, 4, 5].map(weight => getCalendarWeightVisual(weight, category));
  assert.ok(styles.every(style => style.progressColor === category));
  assert.equal(styles[0]!.color, '#70757e');
  assert.equal(styles[1]!.color, category);
  assert.deepEqual(styles.map(style => style.fontWeight), [400, 400, 400, 400, 700, 700, 700]);
  assert.equal(getCalendarWeightVisual(1, category, 1, []).fontWeight, 400);
  assert.deepEqual(styles.slice(0, 3).map(style => style.backgroundColor), Array(3).fill('transparent'));
  assert.ok(styles.slice(3).every(style => style.backgroundColor === '#3E7857'));
  assert.ok(styles[4]!.fontSize < styles[5]!.fontSize && styles[5]!.fontSize < styles[6]!.fontSize);
  assert.equal(getCalendarWeightVisual(0).color, '#000000');
  assert.equal(getCalendarWeightVisual(3).progressColor, '#000000');
});
