import assert from 'node:assert/strict'
import test from 'node:test'
import { JSDOM } from 'jsdom'
import { EBOOK_SEARCH_LIMIT, ebookTextNodes, highlightEbookMatches, searchEbook } from '../src/standard/library/library/ebookFullText.ts'

test('search results and document highlights share literal, case-insensitive ordinals', () => {
  const dom = new JSDOM('<body><p>İ [A+B] before</p><p>\n[A+b] and [a+b]</p></body>')
  const root = dom.window.document.body
  globalThis.NodeFilter = dom.window.NodeFilter
  try {
    const corpus = [{ anchor: 'chapter', title: 'Chapter', segments: ebookTextNodes(root).map(node => node.data) }]
    const found = searchEbook(corpus, '  [a+b]  ')
    assert.equal(found.total, 3)
    assert.equal(found.chapterCount, 1)
    assert.equal(found.results[0].before, 'İ ')
    highlightEbookMatches(root, '[a+b]')
    assert.deepEqual(Array.from(root.querySelectorAll('mark'), mark => [Number(mark.dataset.searchOrdinal), mark.textContent]),
      found.results.map(hit => [hit.matchOrdinal, hit.match]))
    assert.match(root.textContent, /^İ \[A\+B\] before/)
  } finally {
    delete globalThis.NodeFilter
    dom.window.close()
  }
})

test('the result limit caps rendering while counts include all matching chapters', () => {
  const corpus = [
    { anchor: 'first', title: 'First', segments: ['text '.repeat(EBOOK_SEARCH_LIMIT + 23)] },
    { anchor: 'second', title: 'Second', segments: ['TEXT'] },
    { anchor: 'third', title: 'Third', segments: ['no match'] },
  ]
  const found = searchEbook(corpus, 'text')
  assert.equal(found.total, EBOOK_SEARCH_LIMIT + 24)
  assert.equal(found.chapterCount, 2)
  assert.equal(found.results.length, EBOOK_SEARCH_LIMIT)
  assert.equal(found.results.at(-1).matchOrdinal, EBOOK_SEARCH_LIMIT - 1)
  assert.deepEqual(searchEbook(corpus, ' '), { results: [], total: 0, chapterCount: 0 })
})
