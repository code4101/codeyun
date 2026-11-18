import test from 'node:test'
import assert from 'node:assert/strict'
import { groupReadingFigures, structuredBook, structuredPages, structuredPatternGroups } from './structuredBook.ts'
import { readingFlow } from './ocrReadingFlow.ts'

const entries = [
  { id: 'chapter', title: '第1章 用户', page: 29, level: 0 },
  { id: 'section', title: '1.4 模式', page: 36, level: 1 },
  { id: 'pattern', title: '安全探索', page: 37, level: 2 },
  { id: 'next', title: '即时满足', page: 38, level: 2 },
  { id: 'chapter2', title: '第2章 内容', page: 51, level: 0 },
]
test('the pattern index retains same-page entries and excludes ordinary outline descendants', () => {
  const outline = [
    ...entries.slice(0, 2),
    { ...entries[2]!, page: 38 },
    entries[3]!,
    { id: 'subcategory', title: '使用说明', page: 38, level: 3 },
    { id: 'other', title: '原理', page: 45, level: 1 },
    { id: 'detail', title: '补充说明', page: 45, level: 2 },
    entries[4]!,
  ]
  assert.deepEqual(structuredPatternGroups(outline).map(group => ({
    chapter: group.chapter.id, ids: group.patterns.map(entry => entry.id),
  })), [{ chapter: 'chapter', ids: ['pattern', 'next'] }])
})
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
    { kind: 'paragraph', text: '原始正文内容会紧接在识别出的标题下方并保留在阅读视图中', space_before_em: 0 },
    { kind: 'heading', text: 'Save', space_before_em: 0.65 },
    { kind: 'heading', text: '图8-26 Visual Studio', space_before_em: 2 },
  ] } as any
  const blocks = structuredPages([page], section)[0]!.blocks
  assert.deepEqual(blocks.map(b => b.kind), ['heading', 'paragraph', 'paragraph', 'paragraph'])
})

test('figure captions group short OCR fragments while keeping adjacent prose and source anchors', () => {
  const texts = ['这段文字介绍图中的自动完成。', 'GO', 'Search suggestions', 'Save', '图8-22 Amazon', '它是什么']
  const blocks = texts.map((text, index) => ({
    id: String(index), text, kind: index === 5 ? 'heading' as const : 'paragraph' as const,
    font_scale: 1, font_size_estimate_pt: 12, align: 'justify' as const,
    indent_em: 0, space_before_em: 1, line_ids: [], box: [],
  }))
  const groups = groupReadingFigures(readingFlow([{ page: 395, available: true, blocks }]))
  assert.deepEqual(groups.map(group => group.kind), ['text', 'figure', 'text'])
  const figure = groups[1]
  assert.equal(figure?.kind, 'figure')
  assert.deepEqual(figure.fragments.map(item => item.sources[0]?.block.id), ['1', '2', '3'])
})
