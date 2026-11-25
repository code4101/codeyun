import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { NoteFormSelector, type NoteFormSelectorProps } from './NoteFormSelector'

export default defineComponent({
  props: {
    modelValue: String as PropType<string | null>,
    label: String,
    showLabel: Boolean,
    appearance: String as PropType<NoteFormSelectorProps['appearance']>,
    disabled: Boolean,
  },
  emits: { 'update:modelValue': (_value: string) => true, change: (_value: string) => true },
  setup(props, { emit }) {
    const host = shallowRef<HTMLDivElement | null>(null)
    let root: Root | undefined
    let disposed = false
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      const { modelValue, ...view } = props
      root.render(createElement(NoteFormSelector, {
        ...view, value: modelValue, onChange: value => {
          if (disposed || props.disabled) return
          emit('update:modelValue', value)
          emit('change', value)
        },
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => { disposed = true; queueMicrotask(() => root?.unmount()) })
    return () => h('div', { ref: host })
  },
})
