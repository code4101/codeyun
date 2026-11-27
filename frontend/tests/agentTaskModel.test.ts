import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  STATE_LABELS, adoptSubmittedConversation, requestErrorText, submitWithStableKey, taskActions, waitReasonText,
} from '../src/features/agent-tasks/agentTaskModel.ts'
import { draftHasContent, newConversation, roundSessionHint, roundStatusLabel } from '../../integrations/project-graph/overlay/plateConversationModel.ts'

const body = {
  documentId: '42', conversationId: 'conv-1', draftId: 'draft-1', submissionKey: 'ignored', executor: 'cc' as const,
  // Numbered paragraphs and media travel as blocks; nothing is split by text markers.
  blocks: [{ type: 'p', children: [{ text: '1、第一点' }] }, { type: 'p', children: [{ text: '2、第二点' }] }, { type: 'img', url: 'data:x', children: [{ text: '' }] }],
}

test('submission key is the draft id and an unknown outcome replays the identical request once', async () => {
  const sent: unknown[] = []
  const result = await submitWithStableKey(body, async payload => {
    sent.push(payload)
    if (sent.length === 1) throw new Error('network down') // no response: outcome unknown
    return 'ok'
  })
  assert.equal(result, 'ok')
  assert.equal(sent.length, 2)
  assert.equal(sent[0], sent[1], 'replay reuses the frozen payload')
  assert.equal((sent[0] as typeof body).submissionKey, 'draft-1')
  assert.deepEqual((sent[0] as typeof body).blocks, body.blocks)
})

test('explicit server outcomes are never replayed and keep their Chinese message', async () => {
  let calls = 0
  const conflict = Object.assign(new Error('409'), { response: { status: 409, data: { detail: '草稿已变化' } } })
  await assert.rejects(submitWithStableKey(body, async () => { calls++; throw conflict }), conflict)
  assert.equal(calls, 1)
  assert.equal(requestErrorText(conflict), '草稿已变化')
  assert.match(requestErrorText({ response: { status: 403, data: {} } }), /本机管理员/)
  assert.match(requestErrorText(new Error('offline'), '', { submit: true }), /不会重复创建/)
  assert.equal(requestErrorText(new Error('offline'), '读取失败'), '无法连接服务器，请稍后重试')
})

test('every task state has a Chinese label; wait codes translate, actions stay explicit', () => {
  for (const state of ['planning', 'waiting', 'ready', 'running', 'retry_wait', 'verifying', 'completed', 'failed', 'needs_attention', 'cancelled'])
    assert.match(STATE_LABELS[state as keyof typeof STATE_LABELS], /[一-鿿]/)
  assert.equal(waitReasonText('dependency'), '等待前置任务完成')
  assert.equal(waitReasonText('unknown_code'), '等待中')
  assert.equal(waitReasonText('等待 #12 完成'), '等待 #12 完成')
  assert.deepEqual(taskActions({ state: 'completed' }), { cancel: false, retry: false, replan: false })
  assert.equal(taskActions({ state: 'running' }).cancel, true)
  assert.equal(taskActions({ state: 'failed' }).retry, true)
})

test('a new conversation is only an editable draft; nothing is submitted', () => {
  const conversation = newConversation('u1')
  assert.equal(conversation.type, 'codeyun-conversation')
  assert.deepEqual(conversation.children.map(child => child.type), ['codeyun-conversation-draft'])
  assert.equal(conversation.children[0].id, 'draft-u1')
  assert.equal(conversation.children[0].executor, 'cc')
  assert.equal(draftHasContent(conversation.children[0].children), false)
  assert.equal(draftHasContent(body.blocks), true)
  assert.equal(draftHasContent([{ type: 'img', url: 'data:x', children: [{ text: '' }] }]), true)
})

test('round status comes from structured tasks, never from @ text', () => {
  const statuses = [
    { conversationId: 'c', roundId: 'r1', state: 'completed' },
    { conversationId: 'c', roundId: 'r1', state: 'running' },
  ]
  assert.equal(roundStatusLabel(statuses, 'c', 'r1', false), '执行中')
  assert.equal(roundStatusLabel(statuses, 'c', 'r2', true), '已回复')
  assert.equal(roundStatusLabel(statuses, 'c', 'r2', false), '')
})

test('the editor never starts work from mentions or scanning', async () => {
  const kit = await readFile(new URL('../../integrations/project-graph/overlay/plateConversationKit.tsx', import.meta.url), 'utf8')
  assert.doesNotMatch(kit, /mention\.test\(/)
  assert.doesNotMatch(kit, /照常添加 @/)
  const workspace = await readFile(new URL('../src/plugins/modules/project-graph/GraphWorkspace.tsx', import.meta.url), 'utf8')
  assert.doesNotMatch(workspace, /GraphAgentTool|scan\(\)|立即检测/)
})

test('the submitted body is a deep immutable snapshot; later edits never reach a replay', async () => {
  const draft = JSON.parse(JSON.stringify(body))
  const sent: any[] = []
  await submitWithStableKey(draft, async payload => {
    sent.push(payload)
    if (sent.length === 1) { draft.blocks[0].children[0].text = '改过的'; draft.blocks.push({ type: 'p' }); throw new Error('timeout') }
    return 'ok'
  })
  assert.equal(sent[1], sent[0])
  assert.equal(sent[1].blocks[0].children[0].text, '1、第一点')
  assert.equal(sent[1].blocks.length, 3)
  assert.equal(Object.isFrozen(sent[0].blocks[0].children[0]), true)
})

test('a late submit response replaces only that conversation and keeps other local edits', () => {
  const conv = (round: string, draft: string) => ({ type: 'codeyun-conversation', conversationId: 'c1', children: [round, draft].filter(Boolean).map(id => ({ id })) })
  const local = [{ type: 'p', children: [{ text: '本地新写的' }] }, conv('', 'draft-1')]
  const server = [{ type: 'p', children: [{ text: '旧' }] }, conv('turn-1', 'draft-2')]
  const merged = adoptSubmittedConversation(local, server, 'c1')!
  assert.equal((merged[0] as any).children[0].text, '本地新写的')
  assert.deepEqual((merged[1] as any).children.map((child: any) => child.id), ['turn-1', 'draft-2'], 'the old draft is not resurrected')
  assert.equal(adoptSubmittedConversation(local, server, 'missing'), null)
})

test('history rounds are editable notes; labels never restate tabs or controls', async () => {
  const kit = await readFile(new URL('../../integrations/project-graph/overlay/plateConversationKit.tsx', import.meta.url), 'utf8')
  for (const noise of ['我的提问', '· 回复', '追问草稿', '问题草稿', '>执行者', 'codeyun-conversation-label']) assert.ok(!kit.includes(noise), noise)
  assert.ok(!/contentEditable: (locked|false) \}/.test(kit.slice(kit.indexOf('function QuestionBlock'), kit.indexOf('function DraftBlock'))), 'question and answer stay editable')
  assert.match(kit, /pendingDrafts\.has/)
  assert.match(kit, /aria-label="执行者"/)
  assert.doesNotMatch(kit, /<select/)
  assert.match(kit, /className="codeyun-executor-trigger"/)
  assert.match(kit, /role="menuitemradio"/)
  assert.match(kit, /onClick=\{\(\) => chooseExecutor\(option\.id\)\}/)
})

test('a follow-up resumes by default; 新会话提交 is a menu item that sends session new', async () => {
  const kit = await readFile(new URL('../../integrations/project-graph/overlay/plateConversationKit.tsx', import.meta.url), 'utf8')
  assert.match(kit, /onClick=\{\(\) => void submit\(\)\}/)
  assert.match(kit, /role="menuitem"[\s\S]*?onClick=\{\(\) => void submit\('new'\)\}/)
  assert.match(kit, /session === 'new' \? \{ session \} : \{\}/)
  const editor = await readFile(new URL('../src/components/rich-text/plateFrameController.ts', import.meta.url), 'utf8')
  assert.match(editor, /payload\.session === 'new' \? \{ sessionMode: 'new' \}/)
})

test('a round tab hover names the answering agent and its session', () => {
  const answer = (application: string, sessionId?: string) => ({ type: 'codeyun-conversation-answer', application, sessionId, children: [] })
  assert.equal(roundSessionHint([{ type: 'codeyun-conversation-question', children: [] }, answer('claude', 's-1')]), 'Claude Code · 会话 s-1')
  assert.equal(roundSessionHint([answer('codex')]), 'Codex')
  assert.equal(roundSessionHint([]), '')
})
