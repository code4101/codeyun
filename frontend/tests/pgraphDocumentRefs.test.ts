import assert from 'node:assert/strict'
import test from 'node:test'
import { documentRefOf, DOCUMENT_REF_TYPE } from '../src/plugins/modules/project-graph/documentRefs.ts'
import { hasPlateContent, storedPlateValue } from '../src/components/rich-text/plateValue.ts'

const ref = (id: unknown) => [{ type: DOCUMENT_REF_TYPE, resource: 'note', id, children: [{ text: '' }] }]

test('only one exact reference block links a node to a document', () => {
  assert.equal(documentRefOf(ref('123')), '123')
  assert.equal(documentRefOf([...ref('1'), ...ref('2')]), null)
  assert.equal(documentRefOf([{ type: 'p', children: [{ text: '123' }] }]), null)
  assert.equal(documentRefOf(ref('0')), null)
  assert.equal(documentRefOf(ref('12a')), null)
  assert.equal(documentRefOf(null), null)
})

test('a reference is persisted body content, never collapsed to empty', () => {
  assert.ok(hasPlateContent(ref('5')))
  assert.deepEqual(storedPlateValue(ref('5')), ref('5'))
})

test('unresolved imported references are neither bound nor treated as inline bodies', async () => {
  const { nodeBodyState } = await import('../src/plugins/modules/project-graph/documentRefs.ts')
  const unresolved = [{ type: DOCUMENT_REF_TYPE, resource: 'note', unresolved: true, originId: '1', children: [{ text: '' }] }]
  assert.equal(documentRefOf(unresolved), null)
  assert.deepEqual(nodeBodyState(unresolved, true), { kind: 'unresolved', originId: '1' })
  assert.deepEqual(nodeBodyState(ref('9'), true), { kind: 'linked', documentId: '9' })
  assert.deepEqual(nodeBodyState([{ type: 'p', children: [{ text: 'x' }] }], true), { kind: 'inline' })
  assert.deepEqual(nodeBodyState([], false), { kind: 'none' })
  // A reserved block mixed with body content is not a valid reference.
  assert.deepEqual(nodeBodyState([...ref('9'), { type: 'p', children: [{ text: 'x' }] }], true), { kind: 'inline' })
})
