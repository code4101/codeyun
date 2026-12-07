const NEW_WINDOW_TARGET = '_blank'
const WEB_PROTOCOLS = new Set(['http:', 'https:'])

function linkHref(anchor: HTMLAnchorElement) {
  const raw = anchor.getAttribute('href')?.trim()
  if (!raw || raw.startsWith('#') || /^javascript:/i.test(raw)) return null
  try {
    const url = new URL(raw, anchor.ownerDocument.baseURI)
    return WEB_PROTOCOLS.has(url.protocol) ? url.href : null
  } catch {
    return null
  }
}

/** Whether a link should use the site-wide new-window default. Explicit
 *  targets, downloads, fragments and non-web URIs keep their own behavior. */
export function shouldOpenLinkInNewWindow(anchor: HTMLAnchorElement) {
  const target = anchor.getAttribute('target')?.trim()
  if (target && target !== NEW_WINDOW_TARGET) return false
  if (anchor.hasAttribute('download')) return false
  return linkHref(anchor) !== null
}

export function applyDefaultLinkTarget(anchor: HTMLAnchorElement) {
  if (!shouldOpenLinkInNewWindow(anchor)) return false
  if (anchor.target !== NEW_WINDOW_TARGET) anchor.target = NEW_WINDOW_TARGET
  const rel = new Set(anchor.rel.split(/\s+/).filter(Boolean))
  rel.add('noopener')
  anchor.rel = [...rel].join(' ')
  return true
}

/** Apply the site-wide link default to existing and dynamically rendered
 *  anchors, and keep SPA click handlers from replacing the current tab. */
export function installDefaultLinkTargets(doc: Document = document) {
  const view = doc.defaultView
  if (!view) return () => {}
  const ElementType = view.Element
  const AnchorType = view.HTMLAnchorElement

  const applyTree = (node: ParentNode) => {
    if (node instanceof AnchorType) applyDefaultLinkTarget(node)
    for (const anchor of node.querySelectorAll('a[href]')) applyDefaultLinkTarget(anchor as HTMLAnchorElement)
  }

  applyTree(doc)
  const observer = new view.MutationObserver(records => {
    for (const record of records) {
      if (record.type === 'attributes') {
        if (record.target instanceof AnchorType) applyDefaultLinkTarget(record.target)
        continue
      }
      for (const node of record.addedNodes) {
        if (node instanceof ElementType) applyTree(node)
      }
    }
  })
  observer.observe(doc.documentElement, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['href', 'target', 'download'],
  })

  const openInNewWindow = (event: MouseEvent) => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey
        || event.shiftKey || event.altKey) return
    const target = event.target
    const element = target instanceof ElementType ? target : target instanceof view.Node ? target.parentElement : null
    const anchor = element?.closest<HTMLAnchorElement>('a[href]')
    if (!anchor || !applyDefaultLinkTarget(anchor)) return
    // The browser still performs the anchor's default action, but route and
    // component handlers no longer replace the current document.
    event.stopPropagation()
  }
  doc.addEventListener('click', openInNewWindow, true)
  return () => {
    observer.disconnect()
    doc.removeEventListener('click', openInNewWindow, true)
  }
}
