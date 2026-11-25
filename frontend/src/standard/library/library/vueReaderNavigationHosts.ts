import { createElement, type ComponentType } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { computed, defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { libraryReaderThemeClass } from '@/features/reader/readerTheme'
import { ReaderOutlineLevelOptions } from './ReaderOutlineLevelOptions'
import { ReaderTocTree } from './ReaderTocTree'
import type { ReaderTreeItem } from './readerTree'

/** Only Vue slot owners need this adapter. React layouts use the controls directly. */
export function reactHost<Props extends object>(View: ComponentType<Props>, getProps: () => Props) {
  const host = shallowRef<HTMLElement | null>(null)
  let root: Root | undefined
  watchEffect(() => {
    if (!host.value) return
    root ??= createRoot(host.value)
    root.render(createElement(View, getProps()))
  }, { flush: 'post' })
  onBeforeUnmount(() => root?.unmount())
  return () => h('div', { ref: host, style: { display: 'contents' } })
}

export const ReaderTocTreeHost = defineComponent({
  props: {
    items: { type: Array as PropType<ReaderTreeItem[]>, required: true },
    activeId: { type: String, required: true },
    storageKey: { type: String, required: true },
    expandAll: Boolean,
    defaultExpandDepth: Number,
    label: String,
    outlineLevel: Number,
  },
  emits: {
    select: (_id: string) => true,
    'update:outlineLevel': (_level: number) => true,
  },
  setup(props, { emit }) {
    const items = computed(() => props.items.map(item => ({ id: item.id, title: item.title, parentId: item.parentId, number: item.number })))
    return reactHost(ReaderTocTree, () => ({
      items: items.value,
      activeId: props.activeId,
      storageKey: props.storageKey,
      expandAll: props.expandAll,
      defaultExpandDepth: props.defaultExpandDepth,
      label: props.label,
      onSelect: id => emit('select', id),
      outline: props.outlineLevel === undefined ? undefined : {
        level: props.outlineLevel,
        themeClass: libraryReaderThemeClass.value,
        onSelect: level => emit('update:outlineLevel', level),
      },
    }))
  },
})

export const ReaderOutlineLevelOptionsHost = defineComponent({
  props: { modelValue: { type: Number, required: true } },
  emits: { 'update:modelValue': (_level: number) => true },
  setup(props, { emit }) {
    return reactHost(ReaderOutlineLevelOptions, () => ({
      level: props.modelValue,
      onSelect: level => emit('update:modelValue', level),
    }))
  },
})
