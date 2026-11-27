import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, onMounted, shallowRef, watchEffect, type PropType } from 'vue'
import { ProjectGraphCanvas } from '../../src/plugins/modules/project-graph/ProjectGraphCanvas'
import { createGraphCanvasController, graphCanvasEvents } from '../../src/plugins/modules/project-graph/graphCanvasController'
import type { GraphStorage } from '../../src/plugins/modules/project-graph/storage'

/** Mount the standalone canvas in older browser fixtures that drive it through Vue refs. */
export default defineComponent({
  props: {
    documentId: { type: String, required: true },
    title: { type: String, required: true },
    storage: { type: Object as PropType<GraphStorage>, required: true },
    active: { type: Boolean, default: true },
    detailsActive: Boolean,
    detailsTarget: String,
    galleryActive: Boolean,
    sharedToolbar: Boolean,
    viewStateKey: String,
  },
  emits: [...graphCanvasEvents],
  setup(props, { emit, expose }) {
    const element = shallowRef<HTMLDivElement | null>(null)
    const controller = createGraphCanvasController({ ...props }, (name, ...args) => emit(name, ...args))
    let root: Root | undefined
    watchEffect(() => {
      const { documentId: _id, storage: _storage, ...options } = props
      controller.update(options)
    })
    onMounted(() => {
      if (!element.value) return
      root = createRoot(element.value)
      root.render(createElement(ProjectGraphCanvas, { controller }))
    })
    onBeforeUnmount(() => {
      controller.dispose()
      queueMicrotask(() => root?.unmount())
    })
    expose(controller.handle)
    return () => h('div', { ref: element, style: { display: 'contents' } })
  },
})
