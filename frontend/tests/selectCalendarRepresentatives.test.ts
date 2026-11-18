import assert from 'node:assert/strict';
import { test } from 'node:test';
import { selectCalendarRepresentatives } from '../src/standard/notes/center/selectCalendarRepresentatives.ts';

test('late high-weight notes displace early zero-weight candidates before chronological display', () => {
  const notes = Array.from({ length: 100 }, (_, day) => ({ id: day, day, weight: day === 90 ? 2 : day === 95 ? 1 : 0 }));
  const original = [...notes];
  const picked = selectCalendarRepresentatives(notes, 15, (a, b) => b.weight - a.weight, (a, b) => a.day - b.day);
  assert.equal(picked.length, 15);
  assert.ok(picked.some(n => n.id === 90));
  assert.ok(picked.some(n => n.id === 95));
  assert.deepEqual(picked.map(n => n.day), [...picked.map(n => n.day)].sort((a, b) => a - b));
  assert.deepEqual(notes, original);
  const ranked = [...notes].sort((a, b) => b.weight - a.weight);
  assert.deepEqual(selectCalendarRepresentatives(ranked, 15, (a, b) => b.weight - a.weight, (a, b) => a.day - b.day), picked);
});

test('selection honors the supplied view priority and zero limits', () => {
  const notes = [{ day: 1, priority: 0 }, { day: 2, priority: 10 }];
  const byPriority = (a: typeof notes[number], b: typeof notes[number]) => b.priority - a.priority;
  const byDate = (a: typeof notes[number], b: typeof notes[number]) => a.day - b.day;
  assert.deepEqual(selectCalendarRepresentatives(notes, 1, byPriority, byDate), [notes[1]]);
  assert.deepEqual(selectCalendarRepresentatives(notes, 0, byPriority, byDate), []);
});


test('same-weight yearly samples span the year, retaining higher weights first', () => {
  const months = Array.from({ length: 12 }, (_, month) => ({ day: month, weight: 1 }));
  const pick = (notes: typeof months, limit: number) => selectCalendarRepresentatives(notes, limit,
    (a,b) => b.weight-a.weight, (a,b) => a.day-b.day, n=>n.day);
  assert.deepEqual(pick(months,6).map(n=>n.day), [0,2,4,7,9,11]);
  assert.deepEqual(pick([...months].reverse(),6), pick(months,6));
  const weighted = [...months, {day: 5.5, weight: 2}];
  const selected = pick(weighted,4);
  assert.deepEqual(selected.map(n=>n.day), [0,5,5.5,11]);
});

test('time sampling balances sparse periods despite dense early activity', () => {
  const days = [...Array.from({length:100},(_,i)=>i/100), 30,60,90].map(day=>({day}));
  const selected = selectCalendarRepresentatives(days,4,()=>0,(a,b)=>a.day-b.day,n=>n.day);
  assert.deepEqual(selected.map(n=>n.day),[0,30,60,90]);
  const identical = Array.from({length:12},(_,id)=>({id, day:0}));
  const tied = selectCalendarRepresentatives(identical,6,()=>0,(a,b)=>a.id-b.id,n=>n.day);
  assert.equal(new Set(tied).size,6);
});

test('load more preserves existing selections and uses each remaining weight group before falling back', () => {
  const notes = Array.from({ length: 50 }, (_, day) => ({ day, weight: day < 4 ? 2 : day < 20 ? 1 : 0 }));
  const pick = (target: number) => selectCalendarRepresentatives(notes, target,
    (a, b) => b.weight - a.weight, (a, b) => a.day - b.day, n => n.day, 15);
  const pages = [pick(15), pick(30), pick(45)];
  assert.deepEqual(pages.map(page => page.length), [15, 30, 45]);
  assert.ok(pages[0].every(note => pages[1].includes(note)));
  assert.ok(pages[1].every(note => pages[2].includes(note)));
  assert.ok(pages[0].every(note => note.weight > 0));
  assert.equal(pages[1].filter(note => note.weight === 0).length, 10);
  assert.deepEqual(pick(60), notes);
});
