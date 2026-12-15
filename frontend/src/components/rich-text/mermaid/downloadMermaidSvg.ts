/** Download the currently rendered Mermaid SVG without Visimer's pan/zoom
 * transform or interaction hit layers. */
export function downloadMermaidSvg(stage: HTMLElement | null, filename = 'mermaid.svg') {
  const svg = stage?.querySelector('svg')
  if (!svg) return false
  const clone = svg.cloneNode(true) as SVGSVGElement
  clone.style.removeProperty('transform')
  clone.style.removeProperty('width')
  clone.style.removeProperty('height')
  clone.style.removeProperty('max-width')
  clone.querySelectorAll('[data-mw-hit-overlay]').forEach(element => element.remove())
  clone.querySelectorAll('[data-mw-entity]').forEach(element => element.removeAttribute('data-mw-entity'))
  clone.querySelectorAll('.mw-selected').forEach(element => element.classList.remove('mw-selected'))
  clone.querySelectorAll('[contenteditable]').forEach(element => element.removeAttribute('contenteditable'))
  const box = clone.viewBox?.baseVal
  if (box?.width && box?.height) {
    clone.setAttribute('width', String(box.width))
    clone.setAttribute('height', String(box.height))
  }
  const markup = new XMLSerializer().serializeToString(clone)
  const url = URL.createObjectURL(new Blob([markup], { type: 'image/svg+xml' }))
  Object.assign(document.createElement('a'), { href: url, download: filename }).click()
  URL.revokeObjectURL(url)
  return true
}
