import assert from 'node:assert/strict';
import test from 'node:test';
import { requestNoteDetail } from './noteDetailRequest.ts';

test('transient gateway failures recover without losing the body', async () => {
  let calls = 0;
  const delays: number[] = [];
  const body = await requestNoteDetail(async () => {
    if (++calls < 3) throw { response: { status: 502 } };
    return { content: '<p>正文</p>' };
  }, async ms => { delays.push(ms); });
  assert.equal(body.content, '<p>正文</p>');
  assert.deepEqual(delays, [400, 800]);
});

test('persistent failures stop; missing/forbidden notes are never retried', async () => {
  for (const status of [502, 403, 404]) {
    let calls = 0;
    const error = { response: { status } };
    await assert.rejects(requestNoteDetail(async () => { calls++; throw error; }, async () => {}), value => value === error);
    assert.equal(calls, status === 502 ? 3 : 1);
  }
});
