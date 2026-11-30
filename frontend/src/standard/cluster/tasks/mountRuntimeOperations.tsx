import React from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import { RuntimeOperationsView } from './RuntimeOperationsView'
import { createRuntimeOperationsController, type RuntimeOperationsView as OperationsView } from './runtimeOperationsController'
import type { MountedRuntimeOperations, RuntimeOperationsBinding } from './runtimeOperationsContract'

export function mountRuntimeOperations(host: HTMLElement, binding: RuntimeOperationsBinding): MountedRuntimeOperations {
  const controller = createRuntimeOperationsController(binding)
  const root = createRoot(host)
  const render = (view: OperationsView) => flushSync(() => root.render(<RuntimeOperationsView view={view} controller={controller} />))
  const stop = controller.watchView(render)
  function unmount() {
    stop()
    controller.dispose()
    queueMicrotask(() => root.unmount())
  }
  try {
    render(controller.getView())
    controller.mount()
  } catch (error) {
    unmount()
    throw error
  }
  return { update: controller.update, unmount, openDeviceDialog: controller.openDeviceDialog }
}
