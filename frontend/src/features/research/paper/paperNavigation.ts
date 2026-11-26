export interface Hop {
  el: HTMLElement
  off: number
  scroll: number
  from: string
  to: string
  target: string
  away?: boolean
}

export function findPaperScroller(root: HTMLElement | null) {
  for (let el = root?.parentElement; el; el = el.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(el).overflowY)) return el
  }
  return null
}

/** 阅读进度按正文块保存，跳转返回则复原链接离正文栏顶边的距离。 */
export function createPaperNavigation(root: () => HTMLElement | null, positionKey: () => string) {
  const listeners = new Set<() => void>()
  let snapshot = { scroller: null as HTMLElement | null, trail: [] as Hop[] }
  let saveTimer = 0
  let trailFrame = 0
  let stopRestore: (() => void) | undefined
  const flashTimers = new Map<HTMLElement, number>()

  function publish(trail: Hop[], scroller = snapshot.scroller) {
    snapshot = { scroller, trail }
    for (const listener of listeners) listener()
  }

  function element(id: string) { return root()?.querySelector<HTMLElement>(`[id="${CSS.escape(id)}"]`) }

  function topBlock(scroller: HTMLElement) {
    const top = scroller.getBoundingClientRect().top
    for (const node of root()?.querySelectorAll<HTMLElement>('article > [id]') ?? []) {
      const rect = node.getBoundingClientRect()
      if (rect.bottom > top + 8) return { id: node.id, off: Math.round(top - rect.top) }
    }
    return null
  }

  function savePosition(event: Event) {
    const scroller = findPaperScroller(root())
    if (!scroller || event.target !== scroller || stopRestore) return
    const key = positionKey()
    clearTimeout(saveTimer)
    saveTimer = window.setTimeout(() => {
      if (!scroller.isConnected || positionKey() !== key) return
      const at = scroller.scrollTop < 40 ? null : topBlock(scroller)
      try {
        if (at) localStorage.setItem(key, JSON.stringify(at))
        else localStorage.removeItem(key)
      } catch { /* Browser storage is optional. */ }
    }, 300)
  }

  function cancelPosition() {
    clearTimeout(saveTimer)
    stopRestore?.()
  }

  function restorePosition() {
    cancelPosition()
    let at: { id: string; off: number } | null = null
    try { at = JSON.parse(localStorage.getItem(positionKey()) || 'null') } catch { /* Ignore invalid preferences. */ }
    const scroller = findPaperScroller(root())
    if (!scroller || typeof at?.id !== 'string' || !Number.isFinite(at.off)) return
    const { id, off } = at
    function aim() {
      const node = element(id)
      if (node && scroller) scroller.scrollTop += node.getBoundingClientRect().top - scroller.getBoundingClientRect().top + off
    }
    const observer = new ResizeObserver(aim)
    const events = ['wheel', 'touchstart', 'keydown', 'mousedown'] as const
    const timer = window.setTimeout(stop, 4000)
    function stop() {
      observer.disconnect()
      clearTimeout(timer)
      for (const type of events) window.removeEventListener(type, stop, true)
      stopRestore = undefined
    }
    stopRestore = stop
    aim()
    const article = root()?.querySelector('article')
    if (article) observer.observe(article)
    for (const type of events) window.addEventListener(type, stop, { capture: true, passive: true })
  }

  function dropReturned() {
    trailFrame = 0
    const { scroller, trail } = snapshot
    if (!scroller) return
    const rect = scroller.getBoundingClientRect()
    let count = trail.length
    while (count) {
      const hop = trail[count - 1]!
      const anchor = hop.el.getBoundingClientRect()
      const seen = hop.el.isConnected ? anchor.bottom > rect.top && anchor.top < rect.bottom
        : Math.abs(scroller.scrollTop - hop.scroll) < scroller.clientHeight / 2
      if (!seen) { hop.away = true; break }
      if (!hop.away) break
      count--
    }
    if (count < trail.length) publish(trail.slice(0, count))
  }

  function scheduleTrail() {
    if (!trailFrame) trailFrame = requestAnimationFrame(dropReturned)
  }

  function push(el: HTMLElement, target: string, from: string, to: string) {
    const scroller = findPaperScroller(root())
    if (!scroller) return
    if (snapshot.scroller !== scroller) {
      snapshot.scroller?.removeEventListener('scroll', scheduleTrail)
      scroller.addEventListener('scroll', scheduleTrail, { passive: true })
    }
    publish([...snapshot.trail, { el, target, from, to, scroll: scroller.scrollTop,
      off: el.getBoundingClientRect().top - scroller.getBoundingClientRect().top }], scroller)
  }

  function back(index: number) {
    const { scroller, trail } = snapshot
    const hop = trail[index]
    if (!scroller || !hop) return
    publish(trail.slice(0, index))
    const { el } = hop
    const top = el.isConnected ? scroller.scrollTop + el.getBoundingClientRect().top - scroller.getBoundingClientRect().top - hop.off : hop.scroll
    scroller.scrollTo({ top })
    if (el.isConnected) {
      clearTimeout(flashTimers.get(el))
      el.classList.add('jt-flash')
      flashTimers.set(el, window.setTimeout(() => { el.classList.remove('jt-flash'); flashTimers.delete(el) }, 1600))
    }
  }

  function jump(id: string) {
    const target = element(id)
    target?.closest('details')?.setAttribute('open', '')
    target?.scrollIntoView({ block: 'start' })
  }

  function clearTrail() {
    snapshot.scroller?.removeEventListener('scroll', scheduleTrail)
    cancelAnimationFrame(trailFrame)
    trailFrame = 0
    publish([], null)
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    topBlock, savePosition, restorePosition, cancelPosition, push, back, jump, clearTrail,
    dispose() {
      cancelPosition()
      listeners.clear()
      clearTrail()
      for (const [el, timer] of flashTimers) { clearTimeout(timer); el.classList.remove('jt-flash') }
      flashTimers.clear()
    },
  }
}
