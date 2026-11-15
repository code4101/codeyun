import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import test from 'node:test'
import { localizeAuthorNames } from '../src/research/components/paper/authorNames.ts'

const { JSDOM } = createRequire(import.meta.url)('jsdom')
const names = { 'Tao Yu': { zh: '余涛', id: 'tao-yu' }, 'Xinzhuang Xiong': { zh: '熊鑫庄' }, 'Mengqi Yuan': { zh: null } }

test('正文姓名复用核实映射，保留上标和英文悬浮提示', () => {
  const doc = new JSDOM('').window.document as Document
  const result = localizeAuthorNames('<span class="s" data-s="0">Tao Yu<sup>1</sup>指导，Xinzhuang Xiong参与。</span>', names, doc)
  const root = doc.createElement('div'); root.innerHTML = result
  assert.equal(root.textContent, '余涛1指导，熊鑫庄参与。')
  assert.equal(root.querySelector('sup')?.textContent, '1')
  assert.equal(root.querySelector('[data-paper-author=tao-yu]')?.getAttribute('title'), 'Tao Yu')
  assert.equal(root.querySelector('.s')?.getAttribute('data-s'), '0')
  assert.equal(localizeAuthorNames(result, names, doc), result)
})

test('不改链接属性、代码、未知姓名或姓名片段', () => {
  const doc = new JSDOM('').window.document as Document
  const html = '<a href="/Tao Yu" title="Tao Yu">Tao Yu</a><code>Tao Yu</code><pre>Tao Yu</pre><p>Mengqi Yuan; Tao Yux; XTao Yu</p>'
  const root = doc.createElement('div'); root.innerHTML = localizeAuthorNames(html, names, doc)
  assert.equal(root.querySelector('a')?.getAttribute('href'), '/Tao Yu')
  assert.equal(root.querySelector('a')?.textContent, '余涛')
  assert.equal(root.querySelector('code')?.textContent, 'Tao Yu')
  assert.equal(root.querySelector('pre')?.textContent, 'Tao Yu')
  assert.equal(root.querySelector('p')?.textContent, 'Mengqi Yuan; Tao Yux; XTao Yu')
  assert.equal(localizeAuthorNames(html, {}, doc), html)
})
