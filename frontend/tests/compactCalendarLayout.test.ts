import assert from 'node:assert/strict';
import { test } from 'node:test';
import { compactCalendarDay, compactProgress, type CompactItem } from '../src/standard/notes/center/compactCalendarLayout.ts';

const item = (id: string, title = '-', height = 20): CompactItem => ({ id, title, height, fontSize: 12, badge: false });

const rowCount = (plan: ReturnType<typeof compactCalendarDay>) =>
  new Set(plan.items.map(entry => entry.y)).size + Number(plan.hiddenCount > 0);

test('days with at most seven notes use individual full-width rows', () => {
  const notes = Array.from({ length: 7 }, (_, i) => item(String(i)));
  assert.equal(compactCalendarDay([], 180).height, 0);
  const plan = compactCalendarDay(notes, 180);
  assert.equal(rowCount(plan), 7);
  assert.ok(plan.items.every(entry => entry.width === 180));
});

test('only raises the compression weight when a lower level cannot fit the full day', () => {
  const plan = (topCount: number, lowWeight: number, lowCount: number) => {
    const notes = Array.from({ length: topCount + lowCount }, (_, i) => ({
      ...item(String(i), '项目进展'), weight: i < topCount ? 2 : lowWeight,
    }));
    return compactCalendarDay(notes, 180);
  };
  for (const weight of [0, 1]) {
    const result = plan(4, weight, 8);
    assert.equal(result.hiddenCount, 0);
    assert.ok(result.items.slice(0, 4).every(entry => entry.width === 180));
    assert.ok(result.items.slice(4).some(entry => entry.width < 180));
  }
  const crowded = plan(5, 1, 10);
  assert.equal(crowded.hiddenCount, 0);
  assert.ok(rowCount(crowded) <= 7);
  assert.ok(crowded.items.slice(0, 5).some(entry => entry.width < 180));
});

test('overflow fits on the seventh row, keeps the highest priority prefix and expands without losing nodes', () => {
  const notes = Array.from({ length: 19 }, (_, i) => ({
    ...item(String(i), '项目工作进展', i % 3 ? 20 : 28), badge: i % 2 === 0,
  }));
  for (const width of [60, 120, 193, 340]) {
    const plan = compactCalendarDay(notes, width);
    assert.ok(rowCount(plan) <= 7);
    assert.deepEqual(plan.items.map(entry => entry.id), notes.slice(0, plan.items.length).map(entry => entry.id));
    assert.equal(plan.items.length + plan.hiddenCount, notes.length);
    for (const [i, entry] of plan.items.entries()) {
      assert.ok(entry.width >= (notes[i].badge ? 39 : 24));
      assert.ok(entry.x + entry.width <= width + .01);
      if (plan.moreTop !== undefined) assert.ok(entry.y + entry.height < plan.moreTop);
      if (!i) continue;
      const prev = plan.items[i - 1];
      assert.ok(entry.y > prev.y ? entry.y >= prev.y + prev.height : entry.x >= prev.x + prev.width);
    }
  }
  const narrow = compactCalendarDay(notes, 60);
  assert.equal(narrow.hiddenCount, 13);
  assert.equal(rowCount(narrow), 7);
  const expanded = compactCalendarDay(notes, 60, true);
  assert.equal(expanded.hiddenCount, 0);
  assert.equal(rowCount(expanded), 19);
});

test('the configured row limit includes the overflow row and does not limit expansion', () => {
  const notes = Array.from({ length: 12 }, (_, i) => item(String(i)));
  for (const limit of [1, 4, 10]) {
    const plan = compactCalendarDay(notes, 30, false, limit);
    assert.equal(rowCount(plan), limit);
    assert.equal(plan.hiddenCount, notes.length - limit + 1);
    assert.equal(rowCount(compactCalendarDay(notes, 30, true, limit)), notes.length);
  }
  assert.deepEqual(compactCalendarDay(notes, 30, false, NaN), compactCalendarDay(notes, 30));
});

test('optical progress is bounded and monotone, preserves endpoints and enlarges tiny fills', () => {
  for (const fraction of [1, .6, .3, .1]) {
    assert.equal(compactProgress(0, fraction), 0);
    assert.equal(compactProgress(1, fraction), 1);
    const values = [0, .001, .03, .5, .9, 1].map(p => compactProgress(p, fraction));
    assert.deepEqual(values, [...values].sort((a, b) => a - b));
    assert.ok(values.every(value => value >= 0 && value <= 1));
  }
  assert.equal(compactProgress(.5, 1), .5);
  assert.ok(compactProgress(.03, .3) * 30 > 2.5);
});
