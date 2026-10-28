import assert from 'node:assert/strict';
import test from 'node:test';
import { createAttachmentCache, isAttachmentRef } from './attachmentRefs.ts';

const ref = { $attachment: 'a'.repeat(32) + '.png', sha256: 'a'.repeat(64), size: 3, mime: 'image/png' };

test('referenced attachments are fetched once and keep their reference', async () => {
  const urls: string[] = [];
  const cache = createAttachmentCache(async url => { urls.push(url); return new Response(new Uint8Array([1, 2, 3])); });
  const objects = { '@attachment:x.png': ref, '@attachment:old.png': { value: 'AAAA' }, node: { uuid: 'node' } };
  await Promise.all([cache.prefetch(objects), cache.prefetch(objects)]);
  assert.deepEqual(urls, [`/static/attachments/${ref.$attachment}`], 'one request; inline attachments are not fetched');
  const blob = cache.blob(ref)!;
  assert.equal(blob.type, 'image/png'); assert.equal(blob.size, 3);
  assert.equal(cache.ref(blob), ref, 'capture can reproduce the reference');
  assert.equal(isAttachmentRef({ value: 'AAAA' }), false);
});

test('a failed or mismatched fetch is reported and can be retried', async () => {
  let attempt = 0;
  const cache = createAttachmentCache(async () => ++attempt === 1 ? new Response('', { status: 404 }) : new Response(new Uint8Array([1, 2])));
  await assert.rejects(cache.prefetch({ '@attachment:x.png': ref }), /附件读取失败（404）/);
  await assert.rejects(cache.prefetch({ '@attachment:x.png': ref }), /大小与引用不一致/);
  assert.equal(cache.blob(ref), undefined);
});

test('upload-first: a new blob is uploaded once and then captured as its reference', async () => {
  const cache = createAttachmentCache(async () => { throw new Error('no fetch'); });
  const blob = new Blob([new Uint8Array([9, 9, 9])], { type: 'image/png' });
  let sent = 0;
  const send = async () => { sent++; return { ...ref }; };
  const first = await cache.upload(blob, 'n.png', send), second = await cache.upload(blob, 'n.png', send);
  assert.equal(sent, 1); assert.deepEqual(first, ref); assert.equal(second, first);
  assert.deepEqual(cache.ref(blob), ref); assert.equal(cache.blob(ref), blob);
  await assert.rejects(cache.upload(new Blob([new Uint8Array([1])]), 'x.png', send), /上传结果无效/);
});
