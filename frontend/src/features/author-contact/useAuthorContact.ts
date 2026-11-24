let visible = false
const listeners = new Set<() => void>()

export function subscribeAuthorContact(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function getAuthorContactVisibility() { return visible }

function setAuthorContactVisibility(nextVisible: boolean) {
  if (visible === nextVisible) return
  visible = nextVisible
  listeners.forEach(listener => listener())
}

export function openAuthorContact() { setAuthorContactVisibility(true) }
export function closeAuthorContact() { setAuthorContactVisibility(false) }
