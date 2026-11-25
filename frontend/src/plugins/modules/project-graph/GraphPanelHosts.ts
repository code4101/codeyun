import { createElement, type ComponentType } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, ref, shallowRef, watchEffect, type PropType } from 'vue'
import { GalleryTool, type GalleryControls, type GalleryToolProps } from './GalleryTool'
import { TodoPanel, type TodoPanelProps } from './TodoPanel'
import type { GallerySnapshot } from './gallery'
import './graphPanels.css'

/** Vue owns the dock slots during migration. Each React panel owns its own DOM and lifecycle. */
function panelHost<Props extends object>(Panel: ComponentType<Props>, readProps: () => Props) {
  const host = ref<HTMLElement | null>(null)
  let root: Root | undefined
  onBeforeUnmount(() => root?.unmount())
  watchEffect(() => {
    if (!host.value) return
    root ??= createRoot(host.value)
    root.render(createElement(Panel, readProps()))
  }, { flush: 'post' })
  return () => h('div', { ref: host, class: 'graph-react-panel-host' })
}

export const GraphGalleryHost = defineComponent({
  props: {
    state: { type: Object as PropType<GallerySnapshot | null>, default: null },
    scope: { type: String, required: true },
    disabled: Boolean,
  },
  emits: {
    command: (_: Parameters<GalleryToolProps['onCommand']>[0]) => true,
    itemDrag: (_: Parameters<GalleryToolProps['onItemDrag']>[0]) => true,
  },
  setup(props, { expose, emit }) {
    const controls = shallowRef<GalleryControls | null>(null)
    const onControls = (next: GalleryControls | null) => { controls.value = next }
    const locked = () => props.disabled || !props.state || props.state.readOnly ||
      controls.value?.scope !== props.scope || controls.value.locked
    expose({
      get scope() { return props.scope },
      get locked() { return locked() },
      get searchOpen() { return controls.value?.searchOpen ?? false },
      get creating() { return controls.value?.creating ?? false },
      toggleSearch: () => controls.value?.toggleSearch(),
      toggleCreate: () => { if (!locked()) controls.value?.toggleCreate() },
      canvasDrag: (value: Parameters<GalleryControls['canvasDrag']>[0]) => {
        if (locked()) { controls.value?.canvasDrag({ ...value, phase: 'cancel' }); return }
        return controls.value?.canvasDrag(value)
      },
    } satisfies GalleryControls)
    return panelHost(GalleryTool, () => ({
      scope: props.scope, state: props.state && { ...props.state }, disabled: props.disabled,
      onCommand: command => emit('command', command),
      onItemDrag: drag => emit('itemDrag', drag), onControls,
    }))
  },
})

export const GraphTodoHost = defineComponent({
  props: {
    graphId: { type: String, required: true },
    readOnly: Boolean,
    request: { type: Function as PropType<TodoPanelProps['request']>, required: true },
    href: { type: Function as PropType<TodoPanelProps['href']>, required: true },
    locate: { type: Function as PropType<TodoPanelProps['onLocate']>, required: true },
  },
  setup: props => panelHost(TodoPanel, () => ({
    graphId: props.graphId, readOnly: props.readOnly, request: props.request, href: props.href, onLocate: props.locate,
  })),
})

