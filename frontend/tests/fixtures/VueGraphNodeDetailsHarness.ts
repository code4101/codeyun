import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, onMounted, shallowRef, watchEffect, type PropType } from 'vue'
import { NodeDetailsPanel } from '../../src/plugins/modules/project-graph/NodeDetailsPanel'
import { createNodeDetailsController, type PendingDocumentHost } from '../../src/plugins/modules/project-graph/nodeDetailsController'
import type { NodeDocumentAction } from '../../src/plugins/modules/project-graph/documentRefs'
import type { GraphNodeDetails } from '../../src/plugins/modules/project-graph/storage'

type Controller = ReturnType<typeof createNodeDetailsController>
type View = ReturnType<Controller['getSnapshot']>
export type GraphNodeDetailsHandle = Pick<Controller, 'warm' | 'flush' | 'organize' | 'toggleMode' | 'promote' | 'timeLabel' | 'timeTitle'>
  & Pick<View, 'canShare' | 'pendingStatus' | 'canOrganize' | 'organizing' | 'canEdit' | 'editing' | 'switching' | 'times' | 'documentId' | 'canPromote'>

/** Exposes the standalone document panel to older Vue-based test fixtures. */
export default defineComponent({
  name: 'GraphNodeDetailsHost',
  props: {
    node: { type: Object as PropType<GraphNodeDetails | null>, default: null },
    readOnly: Boolean,
    pendingHost: Object as PropType<PendingDocumentHost>,
    warmEditor: Boolean,
  },
  emits: {
    change: (_id: string, _value: unknown[]) => true,
    document: (_id: string, _action: NodeDocumentAction, _documentId?: string) => true,
  },
  setup(props, { emit, expose }) {
    const element = shallowRef<HTMLDivElement | null>(null)
    const input = () => ({ ...props, node: props.node && { ...props.node } })
    const controller = createNodeDetailsController(input(), {
      change: (id, value) => emit('change', id, value),
      document: (id, action, documentId) => emit('document', id, action, documentId),
    })
    const view = shallowRef(controller.getSnapshot())
    const unsubscribe = controller.subscribe(() => { view.value = controller.getSnapshot() })
    let root: Root | undefined
    watchEffect(() => controller.update(input()))
    onMounted(() => {
      if (!element.value) return
      root = createRoot(element.value)
      root.render(createElement(NodeDetailsPanel, { controller }))
    })
    onBeforeUnmount(() => {
      unsubscribe()
      controller.dispose()
      queueMicrotask(() => root?.unmount())
    })
    expose({
      warm: controller.warm, flush: controller.flush, organize: controller.organize,
      toggleMode: controller.toggleMode, promote: controller.promote,
      timeLabel: controller.timeLabel, timeTitle: controller.timeTitle,
      get canShare() { return view.value.canShare },
      get pendingStatus() { return view.value.pendingStatus },
      get canOrganize() { return view.value.canOrganize },
      get organizing() { return view.value.organizing },
      get canEdit() { return view.value.canEdit },
      get editing() { return view.value.editing },
      get switching() { return view.value.switching },
      get times() { return view.value.times },
      get documentId() { return view.value.documentId },
      get canPromote() { return view.value.canPromote },
    } satisfies GraphNodeDetailsHandle)
    return () => h('div', { ref: element, style: { display: 'contents' } })
  },
})
