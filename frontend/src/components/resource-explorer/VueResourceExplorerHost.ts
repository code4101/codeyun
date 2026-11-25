import { createElement, useLayoutEffect, useRef } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowReactive, shallowRef, Teleport, watch, watchEffect, type PropType } from 'vue'
import { ResourceExplorerView, type ResourceCommand, type ResourceExplorerProps } from './ResourceExplorerView'
import type { ResourceNode, ResourceRow } from './resourceTree'

type SlotName = 'file-icon' | 'label'
type SlotTarget = { slot: SlotName; row: ResourceRow; element: HTMLElement }

function ResourceSlot({ slot, row, publish }: { slot: SlotName; row: ResourceRow; publish: (key: string, target: SlotTarget | null) => void }) {
  const target = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    if (!target.current) return
    const key = JSON.stringify([slot, row.id])
    publish(key, { slot, row, element: target.current })
    return () => publish(key, null)
  }, [slot, row, publish])
  return createElement('span', { ref: target, style: { display: 'contents' } })
}

/** The React tree owns interaction. Legacy video and Codex views can still supply their row content. */
export const VueResourceExplorerHost = defineComponent({
  props: {
    nodes: { type: Array as PropType<ResourceNode[]>, required: true },
    selectedId: String,
    compactFolders: { type: Boolean, default: true },
    label: String,
    multiSelect: Boolean,
    cutIds: Array as PropType<string[]>,
    canDrag: Function as PropType<ResourceExplorerProps['canDrag']>,
    canDrop: Function as PropType<ResourceExplorerProps['canDrop']>,
  },
  emits: {
    open: (_node: ResourceNode) => true,
    toggle: (_path: ResourceNode[], _expanded: boolean, _reason?: 'drag-hover') => true,
    retry: (_node: ResourceNode) => true,
    contextmenu: (_event: MouseEvent, _node: ResourceNode, _selected: ResourceNode[]) => true,
    move: (_sources: ResourceNode[], _target: ResourceNode | null) => true,
    command: (_command: ResourceCommand, _selected: ResourceNode[], _target: ResourceNode | null) => true,
    selection: (_selected: ResourceNode[]) => true,
  },
  setup(props, { slots, emit }) {
    const host = shallowRef<HTMLElement | null>(null)
    const nodes = shallowRef<ResourceNode[]>([])
    const targets = shallowReactive(new Map<string, SlotTarget>())
    let root: Root | undefined
    function publish(key: string, target: SlotTarget | null) {
      if (target) targets.set(key, target)
      else targets.delete(key)
    }
    const slotRenderer = (slot: SlotName) => slots[slot]
      ? (row: ResourceRow) => createElement(ResourceSlot, { slot, row, publish })
      : undefined

    // Publish a new array for in-place updates while retaining the provider's node identities.
    watch(() => props.nodes, tree => { nodes.value = [...tree] }, { deep: true, immediate: true })
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(ResourceExplorerView, {
        ...props, nodes: nodes.value, cutIds: props.cutIds && [...props.cutIds],
        onOpen: node => emit('open', node), onToggle: (path, expanded, reason) => emit('toggle', path, expanded, reason),
        onRetry: node => emit('retry', node), onContextMenu: (event, node, selection) => emit('contextmenu', event, node, selection),
        onMove: (sources, target) => emit('move', sources, target),
        onCommand: (command, selection, target) => emit('command', command, selection, target),
        onSelection: selection => emit('selection', selection),
        renderFileIcon: slotRenderer('file-icon'), renderLabel: slotRenderer('label'),
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => root?.unmount())

    return () => [
      h('div', { ref: host, style: { display: 'contents' } }),
      ...Array.from(targets, ([key, { slot, row, element }]) =>
        h(Teleport, { key, to: element }, slots[slot]?.(slot === 'label' ? { row } : { node: row.node }) ?? [])),
    ]
  },
})
