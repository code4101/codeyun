import test from 'node:test'
import assert from 'node:assert/strict'
import { structuredBook, structuredPages } from './structuredBook.ts'

const entries = [
  { id: 'chapter', title: '第1章 用户', page: 29, level: 0 },
  { id: 'section', title: '1.4 模式', page: 36, level: 1 },
  { id: 'pattern', title: '安全探索', page: 37, level: 2 },
  { id: 'next', title: '即时满足', page: 38, level: 2 },
  { id: 'chapter2', title: '第2章 内容', page: 51, level: 0 },
]
test('outline hierarchy preserves global sources and optional internal headings', () => {
  const book = structuredBook(entries, 542)
  assert.equal(book[2]!.chapter!.id, 'chapter')
  assert.deepEqual(book[2]!.path.map(item => item.id), ['chapter', 'section', 'pattern'])
  assert.equal(book[2]!.end, 38)
  assert.equal(book[0]!.extent, 50)
})
test('an unmatched OCR heading keeps its content instead of showing an empty article', () => {
  const section = structuredBook(entries, 542)[2]!
  const page = { page: 37, available: true, blocks: [{ kind: 'paragraph', text: '正常正文' }] } as any
  assert.equal(structuredPages([page], section)[0]!.blocks[0]!.text, '正常正文')
  const boundary = { page: 38, available: true, blocks: [{ kind: 'paragraph', text: '本节结尾' }, { kind: 'heading', text: '即时满足' }, { kind: 'paragraph', text: '下一节' }] } as any
  assert.deepEqual(structuredPages([boundary], section)[0]!.blocks.map(b => b.text), ['本节结尾'])
})

test('real headings in the OCR margin band survive and prevent cross-page prose merging', () => {
  const section = structuredBook(entries, 542)[2]!
  const page = { page: 37, available: true, blocks: [
    { kind: 'marginal', text: '2.2模式 39', space_before_em: 0 },
    { kind: 'marginal', text: '如何使用', space_before_em: 2 },
    { kind: 'paragraph', text: '原始正文内容', space_before_em: 0 },
  ] } as any
  const blocks = structuredPages([page], section)[0]!.blocks
  assert.deepEqual(blocks.map(b => b.text), ['如何使用', '原始正文内容'])
  assert.equal(blocks[0]!.kind, 'heading')
})
