import { createElement, type ComponentType } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, shallowRef, watchEffect } from 'vue'

/** Temporary mount point for the remaining Vue article and board readers. */
export function usePaperReactHost<Props extends object>(Component: ComponentType<Props>, props: () => Props) {
  const host = shallowRef<HTMLElement>()
  let root: Root | undefined
  const stop = watchEffect(() => {
    if (!host.value) return
    root ??= createRoot(host.value)
    root.render(createElement(Component, props()))
  }, { flush: 'post' })
  onBeforeUnmount(() => {
    stop()
    const mounted = root
    root = undefined
    // Vue can be unmounted from a cleanup in the parent React root.
    if (mounted) queueMicrotask(() => mounted.unmount())
  })
  return host
}
