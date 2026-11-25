import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { EditorTabsView, type EditorTab, type EditorTabsProps } from './EditorTabsView'

/** Renders React tabs next to the actions slot in a Vue workbench. */
export const VueEditorTabsHost = defineComponent({
  props: {
    tabs: { type: Array as PropType<readonly EditorTab[]>, required: true },
    active: { type: String, required: true },
    visible: { type: Boolean, default: true },
    label: String,
    evict: Function as PropType<EditorTabsProps['evict']>,
    evictionPaused: Boolean,
  },
  emits: {
    activate: (_id: string) => true,
    close: (_id: string) => true,
    move: (_id: string, _before: string) => true,
    contextmenu: (_event: MouseEvent, _id: string) => true,
  },
  setup(props, { emit, slots }) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(EditorTabsView, {
        ...props,
        tabs: props.tabs.map(tab => ({ id: tab.id, title: tab.title, closable: tab.closable })),
        onActivate: id => emit('activate', id),
        onClose: id => emit('close', id),
        onMove: (id, before) => emit('move', id, before),
        onContextMenu: (event, id) => emit('contextmenu', event, id),
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => root?.unmount())
    return () => h('div', { class: 'editor-tab-strip', hidden: !props.visible }, [
      h('div', { ref: host, style: { display: 'contents' } }),
      slots.actions?.(),
    ])
  },
})
