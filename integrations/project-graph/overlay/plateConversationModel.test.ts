import assert from 'node:assert/strict';
import test from 'node:test';
import { entryMarkerLength, roundState } from './plateConversationModel.ts';

test('only "+、" entry marker runs are hidden; plain numbering stays', () => {
  assert.equal(entryMarkerLength('+、cc 聚合后'), 2);
  assert.equal(entryMarkerLength('1、  +、标题'), 6);
  assert.equal(entryMarkerLength('+、1、补充'), 4);
  assert.equal(entryMarkerLength('1、普通编号'), 0);
  assert.equal(entryMarkerLength('12、第十二条'), 0);
  assert.equal(entryMarkerLength('普通段落 +、不算'), 0);
  assert.equal(entryMarkerLength(''), 0);
});

test('round dots: answered is done, active work pending, failures need attention', () => {
  const s = (state: string) => [{ conversationId: 'c', roundId: 'r', state }];
  assert.equal(roundState([], 'c', 'r', true), 'done');
  assert.equal(roundState([], 'c', 'r', false), 'draft');
  assert.equal(roundState(s('running'), 'c', 'r', false), 'pending');
  assert.equal(roundState(s('completed'), 'c', 'r', true), 'done');
  assert.equal(roundState(s('failed'), 'c', 'r', false), 'attention');
});
