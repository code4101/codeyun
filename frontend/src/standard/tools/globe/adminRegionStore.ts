import { viewportSamples, type AdminFeature, type AdminViewport } from './adminRegions'
import type { RefinementResult } from './adminRefinement'

export interface AdminWorker {
  onmessage: ((event: MessageEvent<RefinementResult & {id:number}>) => void) | null
  onerror: ((event: Event) => void) | null
  postMessage(message: {id:number; samples?:Array<[number,number] | null>; expanded?:string[]}): void
  terminate(): void
}

/** Only view sampling runs on the main thread. Geometry preparation and queries run in a worker. */
export function createAdminRegions(createWorker: () => AdminWorker = () => new Worker(new URL('./adminRegions.worker.ts', import.meta.url), {type:'module'}) as unknown as AdminWorker) {
  let snapshot: { features: AdminFeature[]; error: string } = { features: [], error: '' }
  const listeners = new Set<() => void>()
  function publish(features = snapshot.features, error = snapshot.error) {
    if (snapshot.features === features && snapshot.error === error) return
    snapshot = { features, error }
    for (const listener of listeners) listener()
  }
  function subscribe(listener: () => void) {
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  }
  let worker: AdminWorker | undefined
  let expanded: string[] = []
  let revision = 0, signature = ''
  let interacting = false
  let lastView: AdminViewport | null = null, enabled = true
  let timer: ReturnType<typeof setTimeout> | undefined
  let cancelIdle: (() => void) | undefined
  let pending: (RefinementResult & {id:number}) | undefined
  // Input cancels queued refinement. Once it settles, a rendering loop must not starve the update.
  function whenIdle(task: () => void) {
    cancelIdle?.()
    const run = () => { cancelIdle=undefined; task() }
    if (typeof requestIdleCallback === 'function') {
      const handle=requestIdleCallback(run, { timeout: 1000 })
      cancelIdle=()=>cancelIdleCallback(handle)
    } else {
      const handle=setTimeout(run,32)
      cancelIdle=()=>clearTimeout(handle)
    }
  }
  function cancel() {
    clearTimeout(timer); cancelIdle?.(); cancelIdle=undefined; pending=undefined
    revision++; worker?.postMessage({id:revision})
  }
  function update(view: AdminViewport | null, active: boolean) {
    lastView=view; enabled=active
    cancel()
    if (!active) { expanded=[]; signature=''; publish(snapshot.features.length ? [] : snapshot.features, ''); return }
    if (interacting || !view || !view.width || !view.height) return
    const id=revision
    timer=setTimeout(() => whenIdle(() => {
      if (id!==revision || interacting || !enabled) return
      try {
        if (!worker) {
          worker=createWorker()
          worker.onmessage=({data}) => {
            if (data.id!==revision || interacting || !enabled) return
            pending=data
            whenIdle(() => {
              const result=pending; pending=undefined
              if (!result || result.id!==revision || interacting || !enabled) return
              expanded = result.expanded
              // Accept the coarse snapshot too: old branch details must disappear
              // before the newly focused branch finishes loading.
              const key=result.features.map(f=>f.properties.code).join(',')
              // Coalesce worker progress and keep identical SVG paths / MapLibre sources intact.
              publish(key === signature ? snapshot.features : result.features, result.error)
              signature = key
            })
          }
          worker.onerror=() => { publish(snapshot.features, '行政区后台加载失败'); worker?.terminate(); worker=undefined }
        }
        worker.postMessage({id,samples:viewportSamples(view),expanded})
      } catch { publish(snapshot.features, '行政区后台加载失败') }
    }),300)
  }
  function setInteracting(value:boolean) {
    if (interacting===value) return
    interacting=value
    if (value) cancel()
    else update(lastView,enabled)
  }
  function dispose() {
    cancel()
    worker?.terminate()
    worker = undefined
    interacting = false
  }
  return { getSnapshot: () => snapshot, subscribe, update, setInteracting, dispose, retry: () => update(lastView, enabled) }
}
