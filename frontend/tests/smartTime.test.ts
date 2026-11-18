import assert from 'node:assert/strict';
import { test } from 'node:test';
import { expandSmartTime, localTimeText, replaceLocalDate, replaceLocalTime } from '../src/utils/smartTime.ts';

test('shorthand preserves omitted components with a baseline, defaulting to zero otherwise', () => {
  assert.equal(expandSmartTime('1610','16:08:06'),'16:10:06');
  assert.equal(expandSmartTime('16:10','16:08:06'),'16:10:06');
  assert.equal(expandSmartTime('16','12:08:06'),'16:08:06');
  assert.equal(expandSmartTime('161000','16:08:06'),'16:10:00');
  assert.equal(expandSmartTime('930'),'09:30:00');
  assert.equal(expandSmartTime('143015'),'14:30:15');
  assert.equal(expandSmartTime('9：30','12:08:06'),'09:30:06');
  for (const value of ['2400','1260','16:10:60','16:x','1610000','']) assert.equal(expandSmartTime(value),null);
});

test('date edits preserve time and reject calendar overflow', () => {
  const original = new Date(2026,2,31,16,8,6,123).getTime();
  const changed = replaceLocalDate(original,'2026/02/28')!;
  const date = new Date(changed);
  assert.deepEqual([date.getFullYear(),date.getMonth(),date.getDate()],[2026,1,28]);
  assert.equal(localTimeText(changed),'16:08:06');
  assert.equal(date.getMilliseconds(),123);
  for (const value of ['2026/02/29','2026/02/30','2026/13/01','2026/01/00']) assert.equal(replaceLocalDate(original,value),null);
  assert.notEqual(replaceLocalDate(original,'2024/02/29'),null);
});

test('time edits preserve date, seconds and milliseconds unless supplied', () => {
  const original = new Date(2026,2,24,16,8,6,123).getTime();
  const changed = replaceLocalTime(original,'1610')!;
  assert.equal(localTimeText(changed),'16:10:06');
  assert.equal(new Date(changed).getDate(),24);
  assert.equal(new Date(changed).getMilliseconds(),123);
  assert.equal(replaceLocalTime(original,'invalid'),null);
});
