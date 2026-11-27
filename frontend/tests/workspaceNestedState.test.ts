import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createWorkspaceState } from '../src/utils/workspaceState.ts'

test('nested edits reach watchers once per batch and keep a stable node identity', async () => {
  const state = createWorkspaceState()
  const tree = state.deepCell([{ id: 'folder', children: [{ id: 'photo', title: 'Before' }] }])
  const image = state.computed(() => tree.value[0].children[0])
  const original = image.value
  const writes: string[] = []
  const titles: Array<string | undefined> = []
  state.watch(tree, value => { writes.push(JSON.stringify(value)) }, { deep: true })
  state.watchEffect(() => { titles.push(image.value?.title) })

  await state.afterUpdate()
  tree.value[0].children[0].title = 'Draft'
  tree.value[0].children[0].title = 'Final'
  await state.afterUpdate()
  assert.equal(image.value, original)
  assert.deepEqual(titles, ['Before', 'Final'])
  assert.equal(writes.length, 1)
  assert.match(writes[0], /"title":"Final"/)

  tree.value[0].children.length = 0
  await state.afterUpdate()
  assert.deepEqual(titles, ['Before', 'Final', undefined])
  assert.equal(writes.length, 2)

  state.dispose()
  tree.value[0].children.push({ id: 'other', title: 'After close' })
  await state.afterUpdate()
  assert.equal(writes.length, 2)
})

test('data deletion and insertion invalidate membership without observing unrelated fields', async () => {
  const state = createWorkspaceState()
  const node = state.deepCell<{ title?: string; order: number }>({ title: 'Photo', order: 0 })
  const selected: boolean[] = []
  state.watchEffect(() => { selected.push('title' in node.value) })
  await state.afterUpdate()
  node.value.order++
  await state.afterUpdate()
  assert.deepEqual(selected, [true])

  delete node.value.title
  await state.afterUpdate()
  node.value.title = 'Restored'
  await state.afterUpdate()
  assert.deepEqual(selected, [true, false, true])
})
