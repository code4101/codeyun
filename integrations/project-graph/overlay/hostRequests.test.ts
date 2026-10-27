import assert from 'node:assert/strict';
import test from 'node:test';
import { createHostRequests } from './hostRequests.ts';

function harness() {
  const sent: { type: string; payload: unknown; id: string }[] = [];
  const requests = createHostRequests((type, payload, id) => sent.push({ type, payload, id }));
  return { sent, requests };
}

test('a write without timeout stays pending past 15s and accepts the late success', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { sent, requests } = harness();
  let outcome: unknown = 'pending';
  const write = requests.request('write', { bytes: 1 }, null).then(value => { outcome = value; }, error => { outcome = error; });
  t.mock.timers.tick(120000);
  await Promise.resolve();
  assert.equal(outcome, 'pending');
  assert.equal(requests.size, 1);
  assert.equal(requests.settle(sent[0]!.id, { revision: 8 }), true);
  await write;
  assert.deepEqual(outcome, { revision: 8 });
  assert.equal(requests.size, 0);
});

test('a genuine host failure rejects the write with the host message', async () => {
  const { sent, requests } = harness();
  const write = requests.request('write', {}, null);
  requests.settle(sent[0]!.id, null, '版本冲突');
  await assert.rejects(write, /版本冲突/);
});

test('bounded requests keep their timeout; a late answer is ignored', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { sent, requests } = harness();
  const read = requests.request('clipboard-read');
  t.mock.timers.tick(15000);
  await assert.rejects(read, /宿主响应超时/);
  assert.equal(requests.settle(sent[0]!.id, 'late'), false);
});

test('disposing the frame rejects pending writes and later requests', async () => {
  const { requests } = harness();
  const write = requests.request('write', {}, null);
  requests.dispose();
  await assert.rejects(write, /编辑器已关闭/);
  await assert.rejects(requests.request('write', {}, null), /编辑器已关闭/);
  assert.equal(requests.size, 0);
});
