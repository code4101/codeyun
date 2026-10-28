import assert from 'node:assert/strict';
import test from 'node:test';
import { gapIndex, gapNeedsParagraph, stripTrailingPlaceholder } from './plateTrailing.ts';

const image = { type: 'img', url: '/a.png', children: [{ text: '' }] };
const empty = { type: 'p', children: [{ text: '' }] };
const text = { type: 'p', children: [{ text: 'hi' }] };

test('the trailing placeholder after an image is never stored', () => {
  assert.deepEqual(stripTrailingPlaceholder([text, image, empty]), [text, image]);
  assert.deepEqual(stripTrailingPlaceholder([text, image, empty, empty]), [text, image]);
});

test('typed text after an image, user blank lines after text and an empty document are kept', () => {
  const typed = [image, { type: 'p', children: [{ text: '继续' }] }];
  assert.equal(stripTrailingPlaceholder(typed), typed);
  const blank = [text, empty];
  assert.equal(stripTrailingPlaceholder(blank), blank);
  assert.deepEqual(stripTrailingPlaceholder([empty]), [empty]);
});

test('clicks between or below blocks resolve to an insertion gap', () => {
  const rects = [{ top: 0, bottom: 100 }, { top: 110, bottom: 200 }];
  assert.equal(gapIndex(rects, 105), 1, 'between two images');
  assert.equal(gapIndex(rects, 50), null, 'inside a block');
  assert.equal(gapIndex(rects, 400), 2, 'below the end');
  const voidBlock = { void: true, emptyParagraph: false }, para = { void: false, emptyParagraph: false };
  assert.equal(gapNeedsParagraph(voidBlock, voidBlock), true);
  assert.equal(gapNeedsParagraph(voidBlock, null), true, 'below a final image');
  assert.equal(gapNeedsParagraph(para, para), false);
  assert.equal(gapNeedsParagraph(voidBlock, { void: false, emptyParagraph: true }), false, 'reuse the placeholder');
});
