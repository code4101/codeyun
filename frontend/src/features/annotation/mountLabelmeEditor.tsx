import React from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import { createLabelmeEditorController, type LabelmeEditorView as EditorView } from './labelmeEditorController'
import { LabelmeEditorView } from './LabelmeEditorView'
import type { LabelmeEditorBinding, MountedLabelmeEditor } from './labelmeEditorContract'

export function mountLabelmeEditor(host: HTMLElement, binding: LabelmeEditorBinding): MountedLabelmeEditor {
  const editor = createLabelmeEditorController(binding)
  const root = createRoot(host)
  // Fit and pointer-centred zoom read the stage bounds after React commits.
  const render = (view: EditorView) => flushSync(() => root.render(<LabelmeEditorView view={view} editor={editor} />))
  const stopRendering = editor.watchView(render)
  function unmount() {
    stopRendering()
    editor.dispose()
    queueMicrotask(() => root.unmount())
  }
  try {
    render(editor.getView())
    editor.mount()
  } catch (error) {
    unmount()
    throw error
  }
  return { update: editor.update, confirmDiscard: editor.confirmDiscard, unmount }
}
