import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, inject, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { ElMessage } from 'element-plus'
import type { NoteNode } from '@/api/notes'
import type { NoteDocResourceAccess } from '@/api/noteDocAccess'
import { accountSessionKey } from '@/store/userStore'
import { NoteDocAccessDialog } from './NoteDocAccessDialog'

/** Keeps the existing v-model contract for notes still hosted in Vue. */
export const VueNoteDocAccessHost = defineComponent({
  props: {
    modelValue: Boolean,
    noteRef: String,
    title: String,
    note: Object as PropType<NoteNode | null>,
  },
  emits: {
    'update:modelValue': (_value: boolean) => true,
    'update:access': (_value: NoteDocResourceAccess) => true,
  },
  setup(props, { emit }) {
    const host = shallowRef<HTMLElement | null>(null)
    const account = inject(accountSessionKey, null)
    let root: Root | undefined
    const close = () => emit('update:modelValue', false)
    const saved = (access: NoteDocResourceAccess) => {
      emit('update:access', access)
      ElMessage.success('权限设置已保存')
    }

    watchEffect(() => {
      if (!host.value) return
      if (!props.modelValue) { root?.render(null); return }
      const numericId = props.note?.numeric_id
      const noteRef = String(props.noteRef || '').trim()
        || String(numericId && numericId > 0 ? numericId : props.note?.id ?? '').trim()
      if (!noteRef) { close(); return }
      root ??= createRoot(host.value)
      root.render(createElement(NoteDocAccessDialog, {
        key: noteRef, noteRef, title: props.title || props.note?.title || '文档', account,
        onClose: close, onSaved: saved,
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => root?.unmount())
    return () => h('div', { ref: host, style: { display: 'contents' } })
  },
})
