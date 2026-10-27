import assert from 'node:assert/strict'
import test from 'node:test'
import { publishDocumentAgentStatus, subscribeDocumentAgentStatus } from '../src/components/rich-text/documentAgentStatus.ts'

test('task view signals expose only round status and keep sources independent', () => {
  const values: unknown[][] = []
  const stop = subscribeDocumentAgentStatus(value => values.push(value))
  const task = { conversationId: 'c1', roundId: 'r1', state: 'running', question: 'private task body' }
  publishDocumentAgentStatus('g1', [task])
  publishDocumentAgentStatus('g2', [{ conversationId: 'c2', roundId: 'r2', state: 'blocked', recoveryScheduled: true }])
  assert.deepEqual(values.at(-1), [
    { conversationId: 'c1', roundId: 'r1', state: 'running', recoveryScheduled: false },
    { conversationId: 'c2', roundId: 'r2', state: 'blocked', recoveryScheduled: true },
  ])
  assert.equal(JSON.stringify(values).includes('private task body'), false)
  publishDocumentAgentStatus('g1', [])
  assert.equal(values.at(-1)?.length, 1)
  const before = values.length
  stop()
  publishDocumentAgentStatus('g2', [])
  assert.equal(values.length, before)
  assert.equal(task.state, 'running')
})
