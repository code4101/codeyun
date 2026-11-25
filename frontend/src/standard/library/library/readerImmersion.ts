import { createReaderWheelTurn } from './readerWheelTurn'

type Layout = 'single' | 'double'
interface ReaderImmersionState {
  active: boolean; layout: Layout; controlsExpanded: boolean; columns: number
  turn: ((direction: number) => void) | null; status: string
}

const storageKey = 'codeyun.reader.pageLayout'

function savedLayout(): Layout {
  try { return localStorage.getItem(storageKey) === 'double' ? 'double' : 'single' }
  catch { return 'single' }
}

/** Fullscreen is a presentation state. The workspace's dock layout and reader instances stay in place. */
export function createReaderImmersion(root: () => HTMLElement | null) {
  let width = 0
  let state: ReaderImmersionState = { active: false, layout: savedLayout(), controlsExpanded: false, columns: 1, turn: null, status: '' }
  const listeners = new Set<() => void>()
  const wheelTurn = createReaderWheelTurn()
  let resize: ResizeObserver | undefined
  let mountedRoot: HTMLElement | null = null
  let ownsNativeFullscreen = false
  let transition = 0

  function update(changes: Partial<ReaderImmersionState>) {
    const next = { ...state, ...changes }
    next.columns = next.active && next.layout === 'double' && width >= 760 ? 2 : 1
    if ((Object.keys(next) as (keyof ReaderImmersionState)[]).every(key => Object.is(state[key], next[key]))) return
    state = next
    listeners.forEach(listener => listener())
  }

  function dismiss(event: PointerEvent) {
    if (state.active && event.target instanceof Element && !event.target.closest('.immersion-controls, .immersion-handle')) update({ controlsExpanded: false })
  }

  function wheel(event: WheelEvent) {
    const { active, turn } = state
    if (!active || !turn || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
    if (!(event.target instanceof Element) || event.target.closest('input, textarea, select, [contenteditable="true"], [role="dialog"], [role="menu"], .immersion-controls, .immersion-handle, .el-popper')) return
    const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
    if (!delta) return
    event.preventDefault()
    event.stopPropagation()
    update({ controlsExpanded: false })
    const scale = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? root()?.clientHeight || 700 : 1
    const direction = wheelTurn.push(delta * scale, performance.now())
    if (direction) turn(direction)
  }

  async function enter() {
    if (state.active) return
    const ticket = ++transition, element = mountedRoot ?? root()
    update({ active: true, controlsExpanded: false })
    wheelTurn.reset()
    try {
      await element?.requestFullscreen?.()
      if (ticket !== transition && !state.active && element && document.fullscreenElement === element) await document.exitFullscreen()
    } catch { /* Browsers that deny fullscreen use the in-page layout. */ }
  }

  async function exit() {
    ++transition
    const element = mountedRoot ?? root()
    update({ active: false, controlsExpanded: false })
    wheelTurn.reset()
    if (element && document.fullscreenElement === element) await document.exitFullscreen().catch(() => undefined)
  }

  function fullscreenChanged() {
    if (mountedRoot && document.fullscreenElement === mountedRoot) ownsNativeFullscreen = true
    else if (ownsNativeFullscreen) {
      ownsNativeFullscreen = false
      ++transition
      wheelTurn.reset()
      update({ active: false, controlsExpanded: false })
    }
  }

  function key(event: KeyboardEvent) {
    if (state.active && event.key === 'Escape') void exit()
  }

  function mount() {
    if (mountedRoot) return
    const element = root()
    if (!element) return
    mountedRoot = element
    width = element.clientWidth || window.innerWidth
    update({})
    resize = new ResizeObserver(entries => { width = entries[0]?.contentRect.width || window.innerWidth; update({}) })
    resize.observe(element)
    document.addEventListener('fullscreenchange', fullscreenChanged)
    document.addEventListener('keydown', key)
  }

  function dispose() {
    resize?.disconnect()
    resize = undefined
    document.removeEventListener('fullscreenchange', fullscreenChanged)
    document.removeEventListener('keydown', key)
    void exit()
    mountedRoot = null
    ownsNativeFullscreen = false
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    setLayout(layout: Layout) {
      if (layout === state.layout) return
      update({ layout })
      try { localStorage.setItem(storageKey, layout) } catch { /* Session setting. */ }
    },
    setControls(controlsExpanded: boolean) { update({ controlsExpanded }) },
    setTurn(turn: ReaderImmersionState['turn']) { update({ turn }) },
    setStatus(status: string) { update({ status }) },
    enter, exit, dismiss, wheel, mount, dispose,
  }
}

export type ReaderImmersion = ReturnType<typeof createReaderImmersion>
