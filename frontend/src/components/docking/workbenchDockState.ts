import {
  bounded, createDockLayout, defaultDockSizes, locateTool, maximumDockSize, minimumDockSizes,
  moveDockTool, openDockTool, restoreDockLayout, selectDockTool, type DockLayout, type DockSide, type DockTool,
} from './dockLayout'
import type { DockToolRequest } from './WorkbenchDock'

export function createWorkbenchDockState(storageKey: string | null, tools: readonly DockTool[],
  initialSizes: Partial<Record<DockSide, number>> = {},
) {
  let saved: { version?: unknown } | null = null
  try { if (storageKey) saved = JSON.parse(localStorage.getItem(storageKey) || 'null') } catch { /* Storage is optional. */ }
  const restored = restoreDockLayout(tools, saved)
  if (saved?.version !== 1 && saved?.version !== 2) {
    for (const [side, size] of Object.entries(initialSizes) as [DockSide, number][]) restored.regions[side].size = size
  }
  let snapshot = { layout: restored, request: null as DockToolRequest | null }
  const listeners = new Set<() => void>()

  function commit(layout: DockLayout, request = snapshot.request) {
    snapshot = { layout, request }
    try { if (storageKey) localStorage.setItem(storageKey, JSON.stringify(layout)) } catch { /* Layout still works in memory. */ }
    for (const listener of [...listeners]) listener()
  }

  function change(mutate: (layout: DockLayout) => void, request = snapshot.request) {
    const layout = structuredClone(snapshot.layout)
    mutate(layout)
    commit(layout, request)
  }

  return {
    tools,
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    open(id: string, exclusive?: boolean) {
      if (tools.some(tool => tool.id === id)) change(layout => openDockTool(layout, id, exclusive), { id })
    },
    close(id: string) {
      const side = locateTool(snapshot.layout, id)
      if (side) change(layout => { layout.regions[side].active = layout.regions[side].active.filter(active => active !== id) }, { id, action: 'close' })
    },
    requestTool(request: DockToolRequest | null) { commit(snapshot.layout, request) },
    restore(saved: unknown) { commit(restoreDockLayout(tools, saved), null) },
    toggle(id: string, additive = false) { change(layout => selectDockTool(layout, id, additive)) },
    move(id: string, side: DockSide, before?: string) { change(layout => moveDockTool(layout, id, side, before)) },
    toggleRegion(side: DockSide) { change(layout => { layout.regions[side].visible = !layout.regions[side].visible }) },
    resize(side: DockSide, size: number, max = maximumDockSize) {
      change(layout => {
        const min = minimumDockSizes[side]
        layout.regions[side].size = bounded(size, defaultDockSizes[side], min, Math.max(min, max))
      })
    },
    split(side: DockSide, first: string, second: string, ratio: number) {
      change(layout => {
        const weights = layout.regions[side].weights
        const total = (weights[first] ?? 1) + (weights[second] ?? 1)
        const value = bounded(ratio, .5, .1, .9)
        weights[first] = total * value
        weights[second] = total * (1 - value)
      })
    },
    reset() { commit(createDockLayout(tools)) },
  }
}
