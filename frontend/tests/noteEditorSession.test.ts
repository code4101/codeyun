import assert from 'node:assert/strict'
import test from 'node:test'
import type { NoteNode } from '../src/api/notes'
import { createNoteEditorSession, type NoteEditorOptions } from '../src/features/notes/noteEditorSession'

test('editor callbacks from an earlier session cannot edit a reopened document', async () => {
  const note: NoteNode = {
    id: 10, title: '原笔记', content: '<p>正文</p>', format_type: 'html',
    version: 1, weight: 1, private_level: 0, can_edit: true,
    created_at: 1, updated_at: 1, start_at: 1,
  }
  const writes: Array<{ id: string; title?: string }> = []
  const options: NoteEditorOptions = {
    modelValue: note,
    onSave: async (updated, patch) => {
      writes.push({ id: String(updated.id), title: patch?.title })
      return updated
    },
  }
  const session = createNoteEditorSession(options, {
    onUpdate() {}, onSaved() {}, onDraft() {}, onDirty() {}, onEditBody() {}, onViewChange() {},
    notice() {}, chooseConflict: async () => false,
  })
  const view = () => session.getView({ categories: [], onCategoryOpen() {}, onCategoryHelp() {}, onCategoryManage() {} })
  try {
    await session.receive()
    const beforePermissionChange = view()
    options.readonly = true
    await session.receive()
    beforePermissionChange.title!.onChange('已被撤销权限的编辑')
    assert.equal(view().title?.readonly, true)
    assert.equal(session.note?.title, note.title)

    options.readonly = false
    await session.receive()
    beforePermissionChange.title!.onChange('旧编辑器延迟提交')
    beforePermissionChange.body!.onChange('<p>旧内容</p>', 'editor')
    assert.equal(session.note?.title, note.title)
    assert.equal(session.note?.content, note.content)
    assert.deepEqual(writes, [])

    view().title!.onChange('本次编辑')
    assert.equal(await session.flush(), true)
    assert.deepEqual(writes, [{ id: '10', title: '本次编辑' }])
  } finally {
    session.dispose()
  }
})
