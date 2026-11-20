import test from 'node:test'
import assert from 'node:assert/strict'
import { structuredPatternGroups } from './structuredBook.ts'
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
test('continuous text joins a paragraph across source pages and keeps a following heading searchable', () => {
  const block = (id: string, text: string, kind: 'paragraph' | 'heading' = 'paragraph') => ({
    id, text, kind, font_scale: 1, font_size_estimate_pt: 12, align: 'justify' as const,
    indent_em: 0, space_before_em: 0, line_ids: [], box: [],
  })
  const flow = readingFlow([
    { page: 42, available: true, blocks: [block('a', '跨页的句子')] },
    { page: 43, available: true, blocks: [block('b', '接在同一个段落里。'), block('c', '下一节', 'heading')] },
  ])
  assert.deepEqual(flow.map(item => item.block?.text), ['跨页的句子接在同一个段落里。', '下一节'])
  assert.deepEqual(flow[0]?.sources.map(source => source.page), [42, 43])
})
