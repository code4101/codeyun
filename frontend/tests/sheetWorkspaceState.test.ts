import { strict as assert } from 'node:assert'
import { test } from 'node:test'
import { createSheetWorkspaceState, setSheetField } from '../src/standard/notes/components/sheetWorkspaceState.ts'

test('workbook writes coalesce and render establishes the grid host before layout work', async () => {
  const state = createSheetWorkspaceState()
  const sheet = state.cell(1)
  const host = state.cell<number | null>(null)
  const trace: string[] = []
  state.watch(sheet, (value, previous) => {
    trace.push(`render:${previous}->${value}`)
    host.value = value
  })
  state.watch([sheet, host], ([value, element], _, onCleanup) => {
    trace.push(`layout:${value}/${element}`)
    onCleanup(() => trace.push(`detach:${element}`))
  }, { phase: 'afterRender' })

  sheet.value = 2
  sheet.value = 3
  assert.deepEqual(trace, [])
  await state.afterUpdate(() => trace.push('focus'))
  assert.deepEqual(trace, ['render:1->3', 'layout:3/3', 'focus'])

  sheet.value = 4
  state.dispose()
  await state.afterUpdate()
  assert.deepEqual(trace, ['render:1->3', 'layout:3/3', 'focus', 'detach:3'])
})

test('draft writes publish snapshots and unrelated host changes skip derived work', async () => {
  const state = createSheetWorkspaceState()
  const route = state.record({ sheetId: 101, readOnly: false })
  const popover = state.cell({ query: '' })
  const before = popover.value
  let reads = 0
  const data = state.computed(() => { reads += 1; return route.sheetId * 2 })
  const readouts: number[] = []
  state.watch(data, value => { readouts.push(value) })
  route.readOnly = true
  setSheetField(popover, 'query', '名称')
  await state.afterUpdate()
  assert.equal(reads, 1)
  assert.equal(before.query, '')
  assert.equal(popover.value.query, '名称')

  route.sheetId = 102
  await state.afterUpdate()
  assert.deepEqual(readouts, [204])
  state.dispose()
})

test('synchronous watches persist each scope before the next render and clean up on disposal', async () => {
  const state = createSheetWorkspaceState()
  const scope = state.cell('draft')
  const note = state.cell('preference')
  const trace: string[] = []
  state.watch(scope, (value, previous, onCleanup) => {
    trace.push(`save:${previous}->${value}:${note.value}`)
    onCleanup(() => trace.push(`close:${value}`))
  }, { phase: 'sync' })
  state.watch(scope, value => { trace.push(`render:${value}`) })

  scope.value = 'first'
  note.value = 'updated'
  scope.value = 'second'
  assert.deepEqual(trace, ['save:draft->first:preference', 'close:first', 'save:first->second:updated'])
  await state.afterUpdate()
  state.dispose()
  scope.value = 'ignored'
  assert.deepEqual(trace.slice(3), ['render:second', 'close:second'])
})
