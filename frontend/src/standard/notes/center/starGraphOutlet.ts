import type { StarGraphCanvasProps } from './StarGraphCanvas'

/** Graph frames notify the canvas without redrawing the diary workbench. */
export function createStarGraphViewState() {
  let snapshot: StarGraphCanvasProps | undefined
  let handleUpdater: ((ids: string[]) => void) | undefined
  const listeners = new Set<() => void>()

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    publish(props: StarGraphCanvasProps) {
      snapshot = props
      for (const listener of [...listeners]) listener()
    },
    bindHandleUpdater(update: (ids: string[]) => void) {
      handleUpdater = update
      return () => { if (handleUpdater === update) handleUpdater = undefined }
    },
    updateHandles: (ids: string[]) => handleUpdater?.(ids),
  }
}

export type StarGraphViewState = ReturnType<typeof createStarGraphViewState>
export type StarGraphOutlet = { target: HTMLElement; view: StarGraphViewState }
