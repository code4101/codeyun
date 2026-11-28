import { createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { NodeDetailsPanel } from '../../src/plugins/modules/project-graph/NodeDetailsPanel'
import { createNodeDetailsController, type NodeDetailsInput } from '../../src/plugins/modules/project-graph/nodeDetailsController'

type DetailsCallbacks = Parameters<typeof createNodeDetailsController>[1]

/** Exercise the production panel and its controller without the rest of GraphWorkspace. */
export function mountNodeDetails(element: HTMLElement, initial: Partial<NodeDetailsInput>, callbacks: Partial<DetailsCallbacks> = {}) {
  let input: NodeDetailsInput = { node: null, readOnly: false, warmEditor: false, pendingHost: undefined, ...initial }
  const controller = createNodeDetailsController(input, {
    change: callbacks.change ?? (() => {}),
    document: callbacks.document ?? (() => {}),
  })
  const root = createRoot(element)
  root.render(createElement(NodeDetailsPanel, { controller }))
  return {
    controller,
    update(patch: Partial<NodeDetailsInput>) {
      input = { ...input, ...patch }
      controller.update(input)
    },
    dispose() {
      root.unmount()
      controller.dispose()
    },
  }
}
