import { useVueNoteTypePalette } from '@/features/notes/useVueNoteTypePalette'
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import type { NoteProgramChannel } from '@/api/notes'
import { getOrderedNodeTypes, getOrderedNoteForms } from '@/features/notes/nodeConfig'
import { NoteProgramBar, noteProgramBarDefaults as defaults } from './NoteProgramBar'

/** Supplies reactive palettes and the legacy v-model events to the React rule editor. */
export default defineComponent({
  props: {
    modelValue: { type: Object as PropType<NoteProgramChannel | null>, default: null },
    title: { type: String, default: defaults.title },
    caption: { type: String, default: defaults.caption },
    helpText: { type: String, default: defaults.helpText },
    hintText: { type: String, default: defaults.hintText },
    emptyText: { type: String, default: defaults.emptyText },
    hiddenLeadingRuleCount: { type: Number, default: defaults.hiddenLeadingRuleCount },
    enableFullText: Boolean,
    inlineRules: Boolean,
    applyText: { type: String, default: defaults.applyText },
    resetText: { type: String, default: defaults.resetText },
    loading: Boolean,
  },
  emits: {
    'update:modelValue': (_value: NoteProgramChannel) => true,
    apply: () => true,
    reset: () => true,
  },
  setup(props, { emit }) {
    const palette = useVueNoteTypePalette()
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    const onChange = (value: NoteProgramChannel) => emit('update:modelValue', value)
    const onApply = () => emit('apply')
    const onReset = () => emit('reset')

    watchEffect(() => {
      if (!host.value) return
      void palette.value
      const categories = getOrderedNodeTypes().map(({ id, label }) => ({ value: id, label }))
      const forms = getOrderedNoteForms().map(({ id, label }) => ({ value: id, label }))
      root ??= createRoot(host.value)
      root.render(createElement(NoteProgramBar, { ...props, fieldOptions: { categories, forms }, onChange, onApply, onReset }))
    }, { flush: 'post' })
    onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
    return () => h('div', { ref: host, class: 'note-program-bar-host', style: { display: 'contents' } })
  },
})
