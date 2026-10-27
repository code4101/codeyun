import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { organizeBlocks } from '../../integrations/project-graph/overlay/documentOrganization.ts'

const p = (text: string, extra: Record<string, unknown> = {}) => ({ type: 'p', children: [{ text }], ...extra })
const fixtures = [
  { blocks: [{ type: 'h2', children: [{ text: '日期' }] },
    { type: 'p', id: 'rich', children: [{ text: '3、摘要', bold: true }] },
    { type: 'img', id: 'image', url: 'data:image/png;base64,AA', children: [{ text: '' }] },
    p('8、第二条'), p('详情')] },
  { blocks: [{ type: 'codeyun-collapse', id: 'open', title: '4、已有条目', collapsed: false, children: [p('已有正文')] }, p('补充')] },
  { blocks: [p('3、待执行', { id: 'question' }), p('@cx 请回答', { id: 'marker' }), p('9、普通条目'), p('正文')] },
  { blocks: [p('1、列表', { listStyleType: 'decimal', indent: 1 }),
    { type: 'code_block', children: [{ type: 'code_line', children: [{ text: '2、代码 @cc' }] }] }] },
  { blocks: [p('1、问题'), p('+、回答', { aiTaskId: 'task' }),
    { type: 'codeyun-collapse', title: 'AI 处理详情', aiTaskId: 'task', collapsed: true, children: [p('详情', { aiTaskId: 'task' })] }, p('后续笔记')] },
  { blocks: [p('1、前条'), p('前文'), p('5、目标'), p('目标正文'), p('7、后条'), p('后文')], only: [3] },
]

test('browser and GAI formatter share the same native block contract', () => {
  const script = `import json,sys\nfrom backend.core.project_graph.document_organize import organize_entries\nvalues=json.load(sys.stdin)\nprint(json.dumps([{'blocks': r.blocks, 'organized': r.organized, 'skipped': len(r.skipped), 'changed': bool(r.organized)} for f in values for r in [organize_entries(f['blocks'], f.get('only'))]],ensure_ascii=False))`
  const expected = JSON.parse(execFileSync('uv', ['run', 'python', '-c', script], {
    cwd: fileURLToPath(new URL('../..', import.meta.url)), input: JSON.stringify(fixtures), encoding: 'utf8',
    env: { ...process.env, PYTHONUTF8: '1' },
  }))
  fixtures.forEach((fixture, index) => {
    const before = structuredClone(fixture.blocks)
    const actual = organizeBlocks(fixture.blocks, fixture.only)
    assert.deepEqual(actual, expected[index], `fixture ${index}`)
    assert.deepEqual(fixture.blocks, before, 'formatter must not mutate editor state')
    // only-mode uses source indices, so a subsequent full organize is separate.
    if (!fixture.only) assert.equal(organizeBlocks(actual.blocks).changed, false)
  })
})

test('manual organization retains rich content, open state and pending question blocks', () => {
  const rich = organizeBlocks(fixtures[0].blocks).blocks
  assert.equal(rich[1].title, '1、摘要')
  assert.equal(rich[1].children[0].children[0].bold, true)
  assert.equal(rich[1].children[1].id, 'image')
  const open = organizeBlocks(fixtures[1].blocks).blocks[0]
  assert.equal(open.collapsed, false)
  assert.deepEqual(open.children, [p('已有正文'), p('补充')])
  const pending = organizeBlocks(fixtures[2].blocks)
  assert.equal(pending.skipped, 1)
  assert.deepEqual(pending.blocks.slice(0, 2), fixtures[2].blocks.slice(0, 2))
})
