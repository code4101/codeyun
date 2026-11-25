import { useEffect, useState } from 'react'
import { bounded, createDockLayout, defaultDockSizes, maximumDockSize, minimumDockSizes, moveDockTool, openDockTool, restoreDockLayout, selectDockTool, type DockLayout, type DockSide, type DockTool } from './dockLayout'

export function useDockState(storageKey: string, tool: DockTool, initialSizes: Partial<Record<DockSide, number>>) {
  const [layout, setLayout] = useState(() => {
    let saved: { version?: unknown } | null = null
    try { saved = JSON.parse(localStorage.getItem(storageKey) ?? 'null') } catch { /* Storage is optional. */ }
    const restored = restoreDockLayout([tool], saved)
    if (saved?.version !== 1 && saved?.version !== 2) {
      for (const side of Object.keys(initialSizes) as DockSide[]) {
        restored.regions[side].size = initialSizes[side] ?? defaultDockSizes[side]
      }
    }
    return restored
  })

  useEffect(() => {
    try { localStorage.setItem(storageKey, JSON.stringify(layout)) } catch { /* Layout still works in memory. */ }
  }, [storageKey, layout])

  function update(mutate: (next: DockLayout) => void) {
    setLayout(previous => {
      const next = structuredClone(previous)
      mutate(next)
      return next
    })
  }

  return {
    tool, layout,
    open: () => update(next => openDockTool(next, tool.id)),
    toggle: () => update(next => selectDockTool(next, tool.id)),
    move: (side: DockSide) => update(next => moveDockTool(next, tool.id, side)),
    toggleRegion: (side: DockSide) => update(next => { next.regions[side].visible = !next.regions[side].visible }),
    reset: () => {
      const next = createDockLayout([tool])
      for (const side of Object.keys(initialSizes) as DockSide[]) {
        next.regions[side].size = initialSizes[side] ?? defaultDockSizes[side]
      }
      setLayout(next)
    },
    resize: (side: DockSide, size: number, maximum = maximumDockSize) => update(next => {
      const min = minimumDockSizes[side]
      next.regions[side].size = bounded(size, defaultDockSizes[side], min, Math.max(min, maximum))
    }),
  }
}

export type ReactDockState = ReturnType<typeof useDockState>
