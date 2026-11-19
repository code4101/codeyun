import assert from 'node:assert/strict';
import { test } from 'node:test';
import { compactCalendarWeek, compactProgress, type CompactItem } from '../src/standard/notes/center/compactCalendarLayout.ts';

const item = (id: string, title = '-', height = 20): CompactItem => ({ id, title, height, fontSize: 12, badge: false });

test('packs the weekly bottleneck without needlessly compressing quieter days', () => {
  const days = [Array.from({ length: 12 }, (_, i) => item(String(i))), [item('a'), item('b')], [], [], [], [], []];
  const plans = compactCalendarWeek(days, 180);
  assert.ok(plans[0].height < 12 * 20);
  assert.equal(plans[1].items[0].width, 180);
  assert.equal(plans[1].items[1].width, 180);
  assert.equal(plans[2].height, 0);
});

test('compresses both busy days without losing whole-row notes or undoing packing on a small resize', () => {
  const titles = (lengths: number[], weighted = 0) => lengths.map((length, index) => ({
    ...item(String(index), '事'.repeat(length), index < weighted ? 28 : 20),
    fontSize: 11,
    weight: index < weighted ? 1 : 0,
  }));
  const quiet = titles([9, 11, 12, 10, 8, 13]);
  const tuesday = titles([12, 9, 15, 14, 11, 13, 11, 10, 12, 11, 15, 10, 10, 7, 12, 12, 15, 13]);
  const wednesday = titles([10, 19, 17, 10, 13, 7, 14, 10, 12, 15, 17, 12, 10, 7, 8], 2);
  const days = [quiet, tuesday, wednesday, [], [], [], []];
  let previousHeight = Infinity;
  for (let width = 55; width <= 350; width += 1) {
    const plans = compactCalendarWeek(days, width);
    assert.ok(plans[0].weekHeight <= previousHeight, `week grew at ${width}px`);
    assert.ok(plans.every(plan => plan.height <= plans[0].weekHeight));
    previousHeight = plans[0].weekHeight;
  }
  for (const width of [186, 190, 195]) {
    const [monday, tue, wed] = compactCalendarWeek(days, width);
    assert.ok(Math.max(tue.height, wed.height) <= 250);
    assert.ok(tue.compressed >= 12 && wed.compressed >= 10);
    assert.ok(monday.items.every(entry => entry.width === width));
    assert.ok(wed.items.slice(0, 2).every(entry => entry.x === 0 && entry.width === width));
  }
});

test('preserves row-major order, selectable widths and nonoverlap at different pane widths', () => {
  const notes = Array.from({ length: 19 }, (_, i) => ({ ...item(String(i), i % 4 ? '项目工作进展' : '-', i % 3 ? 20 : 28), badge: i % 2 === 0 }));
  for (const width of [60, 120, 193, 340]) {
    const [plan] = compactCalendarWeek([notes], width);
    assert.deepEqual(plan.items.map(item => item.id), notes.map(item => item.id));
    plan.items.forEach((entry, index) => {
      assert.ok(entry.width >= (notes[index].badge ? 39 : 24));
      assert.ok(entry.x + entry.width <= width + .01);
      if (!index) return;
      const prev = plan.items[index - 1];
      assert.ok(entry.y >= prev.y);
      assert.ok(entry.y > prev.y ? entry.y >= prev.y + prev.height : entry.x >= prev.x + prev.width);
    });
  }
});

test('uses full rows for uncompressible significant long titles', () => {
  const notes = [item('a', '核心项目的重要长标题需要保留足够阅读空间', 50)];
  const [plan] = compactCalendarWeek([notes], 180);
  assert.equal(plan.items[0].width, 180);
});

test('weighted projects keep exclusive full rows while neighboring fragments can still pack', () => {
  const notes = Array.from({ length: 15 }, (_, i) => ({ ...item(String(i)), weight: [0, 7, 14].includes(i) ? .01 : 0 }));
  for (const width of [60, 180, 340]) {
    const [plan] = compactCalendarWeek([notes], width);
    assert.deepEqual(plan.items.map(entry => entry.id), notes.map(entry => entry.id));
    for (const index of [0, 7, 14]) {
      const entry = plan.items[index];
      assert.equal(entry.x, 0);
      assert.equal(entry.width, width);
      assert.equal(plan.items.filter(other => other.y === entry.y).length, 1);
    }
    assert.ok(plan.items.some(entry => entry.width < width));
  }
});

test('does not squeeze a lone active day of long titles into one-character chips', () => {
  const notes = Array.from({ length: 6 }, (_, i) => item(String(i), '重要项目完整任务标题'));
  const [plan] = compactCalendarWeek([notes, [], [], [], [], [], []], 180);
  assert.ok(plan.items.every(entry => entry.width >= 80));
  assert.ok(plan.height >= 60);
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
