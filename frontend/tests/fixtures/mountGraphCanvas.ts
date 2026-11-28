import { createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { ProjectGraphCanvas } from '../../src/plugins/modules/project-graph/ProjectGraphCanvas'
import { createGraphCanvasController, type GraphCanvasEventMap, type GraphCanvasOptions } from '../../src/plugins/modules/project-graph/graphCanvasController'

/** Mount the shipped canvas and controller with an in-memory test storage provider. */
export function mountGraphCanvas(element: HTMLElement, options: GraphCanvasOptions, events: GraphCanvasEventMap = {}) {
  const controller = createGraphCanvasController(options, (name, ...args) => events[name]?.(...args))
  const root = createRoot(element)
  root.render(createElement(ProjectGraphCanvas, { controller }))
  return {
    handle: controller.handle,
    update: controller.update,
    dispose() {
      root.unmount()
      controller.dispose()
    },
  }
}
