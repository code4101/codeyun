import type { HistoryState, RouterHistory } from 'vue-router'

type HistoryListener = Parameters<RouterHistory['listen']>[0]
type NavigationInfo = Parameters<HistoryListener>[2]

/** One browser history for the React driver and the legacy RouterHistory adapter. */
export function createBrowserHistory(host = window): RouterHistory {
  const browser = host.history
  const readLocation = () => host.location.pathname + host.location.search + host.location.hash
  const emptyState = () => ({ position: browser.length - 1, back: null, forward: null, scroll: null })
  const listeners = new Set<HistoryListener>()
  let current = readLocation()
  let state: HistoryState = { ...emptyState(), ...browser.state, current }
  let silentFrom: string | undefined
  browser.replaceState(state, '', current)

  function replace(to: string, data?: HistoryState) {
    state = { ...state, ...browser.state, scroll: null, ...data, current: to, replaced: true }
    browser.replaceState(state, '', to)
    current = to
  }

  function onPop(event: PopStateEvent) {
    const from = current
    const position = Number(state.position)
    current = readLocation()
    state = event.state?.position == null ? { ...emptyState(), current, replaced: true } : event.state
    if (event.state?.position == null) browser.replaceState(state, '', current)
    const delta = event.state?.position == null ? 0 : Number(state.position) - position
    if (silentFrom === from) { silentFrom = undefined; return }
    const info = { type: 'pop', direction: delta === 0 ? '' : delta > 0 ? 'forward' : 'back', delta } as NavigationInfo
    for (const listener of listeners) listener(current, from, info)
  }

  host.addEventListener('popstate', onPop)
  return {
    base: '',
    get location() { return current },
    get state() { return state },
    createHref: path => path,
    replace,
    push(to, data) {
      browser.replaceState({ ...state, ...browser.state, forward: to, scroll: { left: host.scrollX, top: host.scrollY } }, '', current)
      state = { ...data, back: current, current: to, forward: null, position: Number(state.position) + 1, scroll: null, replaced: false }
      browser.pushState(state, '', to)
      current = to
    },
    go(delta, triggerListeners = true) {
      if (!triggerListeners) silentFrom = current
      browser.go(delta)
    },
    listen(listener) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    destroy() {
      listeners.clear()
      host.removeEventListener('popstate', onPop)
    },
  }
}
