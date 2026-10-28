import assert from 'node:assert/strict';
import test from 'node:test';
import { createImageUpload } from './imageUpload.ts';

test('a data image resolves to the uploaded URL without any failure report', async () => {
  const reports: string[] = [];
  const upload = createImageUpload(() => ({ upload: async () => '/static/attachments/a.png', report: r => reports.push(r) }));
  assert.equal(await upload('data:image/png;base64,AA=='), '/static/attachments/a.png');
  assert.equal(await upload('/static/attachments/b.png'), '/static/attachments/b.png', 'existing URLs pass through');
  assert.deepEqual(reports, []);
});

test('a failed upload is reported to the host and rethrown so nothing is inserted', async () => {
  const reports: string[] = [];
  const failing = createImageUpload(() => ({ upload: async () => { throw new Error('文件超过 10MB'); }, report: r => reports.push(r) }));
  await assert.rejects(failing('data:image/png;base64,AA=='), /文件超过 10MB/);
  const missing = createImageUpload(() => ({ report: r => reports.push(r) }));
  await assert.rejects(missing('data:image/png;base64,AA=='), /图片上传不可用/);
  assert.deepEqual(reports, ['文件超过 10MB', '图片上传不可用']);
});
