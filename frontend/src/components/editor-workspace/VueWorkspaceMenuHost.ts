import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { WorkspaceMenuView } from './WorkspaceMenuView'
import type { WorkspaceMenuItem } from './workspaceMenu'

/** Hosts the shared React menu until the remaining Vue workbench layouts are migrated. */
export const VueWorkspaceMenuHost = defineComponent({
  props: {
    items: { type: Array as PropType<WorkspaceMenuItem[]>, required: true },
    disabled: Boolean,
  },
  emits: { select: (_id: string) => true, refresh: () => true },
  setup(props, { emit }) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(WorkspaceMenuView, {
        items: props.items,
        disabled: props.disabled,
        onSelect: id => emit('select', id),
        onRefresh: () => emit('refresh'),
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => root?.unmount())
    return () => h('div', { ref: host, style: { display: 'contents' } })
  },
})
