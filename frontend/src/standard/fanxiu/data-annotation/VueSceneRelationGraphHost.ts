import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import type { Edge, Node } from '@xyflow/react'
import { SceneRelationGraph } from './SceneRelationGraph'

/** The annotation workspace owns selection and the ELK layout. */
export default defineComponent({
  props: {
    nodes: { type: Array as PropType<Node[]>, required: true },
    edges: { type: Array as PropType<Edge[]>, required: true },
    layoutReady: Boolean,
  },
  emits: {
    nodeClick: (_node: Node) => true,
    edgeClick: (_edge: Edge) => true,
  },
  setup(props, { emit }) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(SceneRelationGraph, {
        nodes: props.nodes,
        edges: props.edges,
        layoutReady: props.layoutReady,
        onSelectNode: node => emit('nodeClick', node),
        onSelectEdge: edge => emit('edgeClick', edge),
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => root?.unmount())
    return () => h('div', { ref: host })
  },
})
