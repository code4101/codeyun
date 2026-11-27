import React, { useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import type { createGraphCanvasController } from './graphCanvasController'
import './projectGraphCanvas.css'

/** The caller owns the controller alongside the graph tab. The view owns the iframe. */
export function ProjectGraphCanvas({ controller }: { controller: ReturnType<typeof createGraphCanvasController> }) {
  const frame = useRef<HTMLIFrameElement>(null)
  const presented = useSyncExternalStore(controller.subscribe, controller.handle.isPresented)
  useLayoutEffect(() => {
    if (frame.current) controller.mount(frame.current)
  }, [controller])
  return <iframe ref={frame} src={controller.src} onFocus={controller.focus} title="ProjectGraph 编辑器"
    className={presented ? 'project-graph-frame' : 'project-graph-frame pending'} aria-busy={!presented}
    allow="clipboard-read; clipboard-write" />
}
