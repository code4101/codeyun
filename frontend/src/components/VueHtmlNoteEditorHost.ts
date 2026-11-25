import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect } from 'vue'
import { ElMessage } from 'element-plus'
import { HtmlNoteEditor, type HtmlNoteEditorHandle } from './rich-text/HtmlNoteEditor'

/** Preserves the HTML editor's Vue model and synchronous draft notifications. */
export default defineComponent({
  name: 'VueHtmlNoteEditorHost',
  props: {
    modelValue: String,
    mode: String,
    readOnly: Boolean,
    showToolbar: { type: Boolean, default: true },
    autoFocusOnEmpty: { type: Boolean, default: true },
    embedded: Boolean,
    minHeight: Number,
    layout: String,
    showWrapToggle: Boolean,
  },
  emits: {
    'update:modelValue': (_value: string) => true,
    change: (_value: string) => true,
  },
  setup(props, { emit, expose }) {
    const host = shallowRef<HTMLDivElement | null>(null)
    let root: Root | undefined
    let editor: HtmlNoteEditorHandle | null = null
    let closing = false
    function setEditor(value: HtmlNoteEditorHandle | null) { editor = value }
    expose({
      focus(end) { editor?.focus(end) },
      undo() { editor?.undo() },
      redo() { editor?.redo() },
    } satisfies HtmlNoteEditorHandle)
    function change(value: string) {
      if (closing || props.readOnly) return
      emit('update:modelValue', value)
      emit('change', value)
    }
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(HtmlNoteEditor, {
        ...props, ref: setEditor, onChange: change,
        onNotice: ({ kind, message }) => { if (!closing) ElMessage[kind](message) },
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => { closing = true; queueMicrotask(() => root?.unmount()) })
    return () => h('div', { ref: host, style: { display: 'contents' } })
  },
})
