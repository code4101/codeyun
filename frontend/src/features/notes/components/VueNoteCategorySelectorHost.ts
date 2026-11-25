import { useVueNoteTypePalette } from '@/features/notes/useVueNoteTypePalette'
import { createElement, Fragment } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, onMounted, shallowRef, watchEffect, type PropType } from 'vue'
import { ElMessage } from 'element-plus'
import { ensureNoteTypePaletteLoaded, getOrderedNodeTypes, type NoteTypeAssignment } from '../nodeConfig'
import { NoteCategorySelector, type NoteCategorySelectorProps } from './NoteCategorySelector'
import { NoteTypeManagerDialog } from './NoteTypeManagerDialog'

function loadPalette(force = false) {
  void ensureNoteTypePaletteLoaded(force).catch(error => console.warn('Failed to load note category palette', error))
}

export default defineComponent({
  props: {
    modelValue: Array as PropType<NoteTypeAssignment[] | null>,
    label: String,
    showLabel: Boolean,
    showHelpIcon: Boolean,
    appearance: String as PropType<NoteCategorySelectorProps['appearance']>,
    disabled: Boolean,
  },
  emits: { 'update:modelValue': (_value: NoteTypeAssignment[]) => true, showHelp: () => true },
  setup(props, { emit }) {
    const palette = useVueNoteTypePalette()
    const host = shallowRef<HTMLDivElement | null>(null)
    const managing = shallowRef(false)
    let root: Root | undefined
    let closing = false
    onMounted(() => loadPalette())
    watchEffect(() => {
      if (!host.value) return
      void palette.value
      root ??= createRoot(host.value)
      const { modelValue, ...view } = props
      root.render(createElement(Fragment, null, createElement(NoteCategorySelector, {
        ...view, value: modelValue, categories: getOrderedNodeTypes(),
        onOpen: () => { if (!closing) loadPalette(true) },
        onChange: value => { if (!closing && !props.disabled) emit('update:modelValue', value) },
        onHelp: () => emit('showHelp'),
        onManage: () => { if (!closing && !props.disabled) managing.value = true },
      }), managing.value && !props.disabled && createElement(NoteTypeManagerDialog, {
        onClose: () => { managing.value = false },
        onSaved: message => { if (!closing) { managing.value = false; ElMessage.success(message) } },
      })))
    }, { flush: 'post' })
    onBeforeUnmount(() => { closing = true; queueMicrotask(() => root?.unmount()) })
    return () => h('div', { ref: host })
  },
})
