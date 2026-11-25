import { createElement, useCallback } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, Teleport, watchEffect, type PropType } from 'vue'
import type { DockLayout } from './dockLayout'
import type { DockController } from './useDockLayout'
import { WorkbenchDock } from './WorkbenchDock'

type SetSlot = (name: string, node: HTMLDivElement | null) => void

function SlotTarget({ name, setSlot }: { name: string; setSlot: SetSlot }) {
  const ref = useCallback((node: HTMLDivElement | null) => setSlot(name, node), [name, setSlot])
  return createElement('div', { ref, style: { display: 'contents' } })
}

/** Business slots retain their Vue provider scope while React owns layout and tool interaction. */
export const VueWorkbenchDockHost = defineComponent({
  props: { dock: { type: Object as PropType<DockController>, required: true } },
  setup(props, { slots }) {
    const host = shallowRef<HTMLDivElement | null>(null)
    const targets = shallowRef<Partial<Record<string, HTMLDivElement>>>({})
    let root: Root | undefined
    let disposed = false
    const setSlot: SetSlot = (name, node) => {
      if (disposed || targets.value[name] === node) return
      const next = { ...targets.value }
      if (node) next[name] = node
      else delete next[name]
      targets.value = next
    }
    const outlet = (name: string) => slots[name] ? createElement(SlotTarget, { name, setSlot }) : null
    watchEffect(() => {
      if (!host.value) return
      const dock = props.dock
      const layout = JSON.parse(JSON.stringify(dock.state.value)) as DockLayout
      root ??= createRoot(host.value)
      root.render(createElement(WorkbenchDock, {
        layout, tools: dock.tools, actions: dock, request: dock.toolRequest.value,
        header: outlet('content-header'), children: outlet('default'),
        renderTool: outlet, renderTitle: id => outlet(`${id}-title`), renderActions: id => outlet(`${id}-actions`),
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => { disposed = true; queueMicrotask(() => root?.unmount()) })
    return () => [
      h('div', { ref: host, style: { display: 'contents' } }),
      ...Object.entries(targets.value).filter(([name, target]) => target && slots[name]).map(([name, target]) =>
        h(Teleport, { to: target!, key: name }, slots[name]?.() ?? [])),
    ]
  },
})
