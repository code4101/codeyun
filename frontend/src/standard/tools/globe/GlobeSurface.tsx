import React, { useLayoutEffect, useRef } from 'react'
import { mountGlobe, type GlobeEvents, type GlobeView } from './globeCanvas'

export default function GlobeSurface({ view, events, attempt }: { view: GlobeView; events: GlobeEvents; attempt: number }) {
  const container = useRef<HTMLDivElement>(null)
  const current = useRef({ view, events })
  const engine = useRef<ReturnType<typeof mountGlobe> | null>(null)

  useLayoutEffect(() => {
    const previous = current.current.view
    current.current = { view, events }
    engine.current?.synchronize()
    if (previous.visible !== view.visible) engine.current?.resize()
    else if (previous.country !== view.country || previous.display.autoRegions !== view.display.autoRegions) engine.current?.updateAdminView()
  }, [view, events])

  useLayoutEffect(() => {
    if (!container.current) return
    const mounted = mountGlobe(container.current, () => current.current.view, {
      viewport: value => current.current.events.viewport(value),
      interacting: active => current.current.events.interacting(active),
      selectCountry: name => current.current.events.selectCountry(name),
      selectRegion: feature => current.current.events.selectRegion(feature),
      status: (ready, error) => current.current.events.status(ready, error),
    })
    engine.current = mounted
    return () => { engine.current = null; mounted.dispose() }
  }, [attempt])

  return <div ref={container} className="map-canvas" hidden={!view.visible} />
}
