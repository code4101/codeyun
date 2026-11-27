import assert from 'node:assert/strict'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'
import { readerChapterTarget, readerLocation, readerTarget } from '../src/standard/library/library/bookReaderRoute.ts'

const readerLinks = await build({
  entryPoints: [fileURLToPath(new URL('../src/standard/library/library/readerWorkspaceView.ts', import.meta.url))],
  alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) },
  bundle: true, write: false, format: 'esm',
})
const { readerLocationHref } = await import(`data:text/javascript;base64,${Buffer.from(readerLinks.outputFiles[0].text).toString('base64')}`)

test('reader links contain only a public number and requested reading options', () => {
  const tab = { kind: 'ebook' as const, id: 'ebook:2:hash', publicId: 60000 }
  assert.equal(readerLocationHref(readerLocation(tab)), '/reader?id=60000')
  assert.equal(readerLocationHref(readerLocation({ kind: 'pdf', id: '58429' })), '/reader?id=58429')
  assert.equal(readerLocationHref(readerLocation()), '/reader')
  assert.equal(readerLocationHref(readerLocation({ ...tab, readingMode: 'paginated', bookshelfId: 'shelf' })),
    '/reader?id=60000&bookshelf=shelf&mode=paginated')
})

test('route accepts positive safe numeric identifiers only', () => {
  assert.equal(readerTarget({ id: '58429' }), 58429)
  for (const id of ['', '0', '-1', 'ebook:2:hash', '1.5', '9007199254740992', ['1', '2']]) {
    assert.equal(readerTarget({ id }), undefined)
  }
})

test('chapter links address one book and preserve the chapter in its URL', () => {
  assert.equal(readerLocationHref(readerLocation({ kind: 'ebook', id: '', publicId: 60000 }, { chapter: 'article-28' })),
    '/reader?chapter=article-28&id=60000')
  assert.equal(readerChapterTarget({ id: '60000', chapter: 'article-28' }, 60000), 'article-28')
  assert.equal(readerChapterTarget({ id: '60000', chapter: 'article-28' }, 60001), undefined)
  for (const chapter of ['', ' ', ['article-28'], 'x'.repeat(257)]) {
    assert.equal(readerChapterTarget({ id: '60000', chapter }, 60000), undefined)
  }
})
