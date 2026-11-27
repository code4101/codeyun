import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { ElMessage } from 'element-plus'
import { PlateEditor } from '../../src/components/rich-text/PlateEditor'
import { plateEditorNotReady, type PlateEditorHandle, type PlateEditorOptions } from '../../src/components/rich-text/plateFrameController'

/** Test fixture for consumers that still drive the editor through a Vue model. */
export default defineComponent({
  name: 'VuePlateEditorHarness',
  props: {
    modelValue: { type: String, required: true },
    readOnly: Boolean,
    contentKey: String,
    markdown: Boolean,
    autoFocus: Boolean,
    hideToolbar: Boolean,
    saveOnEnter: Boolean,
    imagePreviews: Object as PropType<PlateEditorOptions['imagePreviews']>,
    imageUploader: Function as PropType<PlateEditorOptions['imageUploader']>,
    submitDraft: Function as PropType<PlateEditorOptions['submitDraft']>,
    agentCapability: Function as PropType<PlateEditorOptions['agentCapability']>,
  },
  emits: {
    'update:modelValue': (_value: string) => true,
    change: (_value: string) => true,
    'scoped-change': (_key: string, _value: string) => true,
    save: () => true,
    cancel: () => true,
    ready: (_root: HTMLElement) => true,
  },
  setup(props, { emit, expose }) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    let editor: PlateEditorHandle | null = null
    let pendingFocus = false
    const setEditor = (next: PlateEditorHandle | null) => {
      editor = next
      if (next && pendingFocus) {
        next.focus()
        pendingFocus = false
      }
    }
    expose({
      captureSnapshot: () => editor?.captureSnapshot(),
      async flush() { await editor?.flush() },
      async organize() {
        if (!editor) throw new Error('请先打开可编辑的 Plate 正文')
        return editor.organize()
      },
      focus() { if (editor) editor.focus(); else pendingFocus = true },
      getMarkdown() {
        if (!editor) throw new Error(plateEditorNotReady)
        return editor.getMarkdown()
      },
      snapshotMarkdown: () => editor?.snapshotMarkdown(),
      get pendingImages() { return editor?.pendingImages ?? 0 },
      async waitForImages() { await editor?.waitForImages() },
    } satisfies PlateEditorHandle)

    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(PlateEditor, {
        ...props,
        ref: setEditor,
        onModelValueChange: value => emit('update:modelValue', value),
        onChange: value => emit('change', value),
        onScopedChange: (key, value) => emit('scoped-change', key, value),
        onSave: () => emit('save'),
        onCancel: () => emit('cancel'),
        onReady: element => emit('ready', element),
        onImageUploadError: message => ElMessage.error(message),
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
    return () => h('div', { style: { display: 'contents' }, ref: host })
  },
})
