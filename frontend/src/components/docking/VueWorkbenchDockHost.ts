import { createElement, useCallback, useLayoutEffect, type ComponentProps, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, Teleport, watchEffect, type PropType, type Slots } from 'vue'
import type { DockLayout } from './dockLayout'
import { WorkbenchDock } from './WorkbenchDock'

type SetSlot = (name: string, node: HTMLDivElement | null) => void

function SlotTarget({ name, setSlot, active, setActive }: {
  name: string; setSlot: SetSlot; active?: boolean; setActive: (name: string, active: boolean) => void
}) {
  const ref = useCallback((node: HTMLDivElement | null) => setSlot(name, node), [name, setSlot])
  useLayoutEffect(() => { if (active !== undefined) setActive(name, active) }, [name, active, setActive])
  return createElement('div', { ref, style: { display: 'contents' } })
}

type WorkbenchProps = ComponentProps<typeof WorkbenchDock>
type DockBinding = WorkbenchProps['actions'] & {
  tools: WorkbenchProps['tools']
  state: Readonly<{ value: DockLayout }>
  toolRequest: Readonly<{ value: WorkbenchProps['request'] }>
}
type HostOptions = Pick<WorkbenchProps, 'contentOnly' | 'contentScroll' | 'nestedMoveMenu' | 'onResized' | 'onContextMenu'> & {
  dock: DockBinding
  onToolVisibility?: (id: string, visible: boolean) => void
}

/** Vue slots retain their providers while the React surface owns layout and tool interaction. */
export function useVueWorkbenchDockHost(slots: Slots, readOptions: () => HostOptions,
  render: (props: WorkbenchProps) => ReactNode = props => createElement(WorkbenchDock, props)) {
  const host = shallowRef<HTMLDivElement | null>(null)
  const targets = shallowRef<Partial<Record<string, HTMLDivElement>>>({})
  const activeTools = shallowRef<Partial<Record<string, boolean>>>({})
  let root: Root | undefined
  let disposed = false
  const setSlot: SetSlot = (name, node) => {
    if (disposed || targets.value[name] === node) return
    const next = { ...targets.value }
    if (node) next[name] = node
    else delete next[name]
    targets.value = next
  }
  const setActive = (name: string, active: boolean) => {
    if (disposed || activeTools.value[name] === active) return
    activeTools.value = { ...activeTools.value, [name]: active }
    readOptions().onToolVisibility?.(name, active)
  }
  const outlet = (name: string, active?: boolean) => slots[name] ? createElement(SlotTarget, { name, setSlot, active, setActive }) : null
  const onResized = () => { if (!disposed) readOptions().onResized?.() }
  const onContextMenu = (event: MouseEvent) => { if (!disposed) readOptions().onContextMenu?.(event) }
  watchEffect(() => {
    if (!host.value) return
    const { dock, contentOnly, contentScroll, nestedMoveMenu, onContextMenu: handlesContextMenu } = readOptions()
    const layout = JSON.parse(JSON.stringify(dock.state.value)) as DockLayout
    root ??= createRoot(host.value)
    root.render(render({
      layout, tools: dock.tools, actions: dock, request: dock.toolRequest.value,
      contentOnly, contentScroll, nestedMoveMenu, onResized, onContextMenu: handlesContextMenu ? onContextMenu : undefined,
      header: outlet('content-header'), children: outlet('default'),
      renderTool: outlet, renderTitle: id => outlet(`${id}-title`), renderActions: id => outlet(`${id}-actions`),
    }))
  }, { flush: 'post' })
  onBeforeUnmount(() => { disposed = true; queueMicrotask(() => root?.unmount()) })
  return () => [
    h('div', { ref: host, style: { display: 'contents' } }),
    ...Object.entries(targets.value).filter(([name, target]) => target && slots[name]).map(([name, target]) =>
      h(Teleport, { to: target!, key: name }, slots[name]?.({ active: activeTools.value[name] ?? false }) ?? [])),
  ]
}

export const VueWorkbenchDockHost = defineComponent({
  inheritAttrs: false,
  props: { dock: { type: Object as PropType<DockBinding>, required: true }, contentOnly: Boolean, nestedMoveMenu: Boolean,
    contentScroll: String as PropType<'auto' | 'hidden'>, onContextMenu: Function as PropType<(event: MouseEvent) => void> },
  emits: { resized: () => true, toolVisibility: (_id: string, _visible: boolean) => true },
  setup(props, { slots, emit }) {
    const onResized = () => emit('resized')
    const onToolVisibility = (id: string, visible: boolean) => emit('toolVisibility', id, visible)
    return useVueWorkbenchDockHost(slots, () => ({ ...props, onResized, onToolVisibility }))
  },
})
