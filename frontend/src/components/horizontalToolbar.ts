import './horizontalToolbar.css'

/** Keeps WangEditor popups above a single-row scroll viewport without moving editor selection. */
export function mountHorizontalToolbar(bar: HTMLElement) {
  const popupSelector = '.w-e-select-list, .w-e-drop-panel, .w-e-bar-item-menus-container'
  const popups = new Map<HTMLElement, string | null>()
  let frame = 0

  function wheel(event: WheelEvent) {
    if (event.ctrlKey || (event.target instanceof Element && event.target.closest(popupSelector))) return
    const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
    const scale = event.deltaMode === 1 ? 20 : event.deltaMode === 2 ? bar.clientWidth : 1
    const before = bar.scrollLeft
    bar.scrollLeft += delta * scale
    if (bar.scrollLeft !== before) event.preventDefault()
  }

  // 下拉菜单进入浏览器顶层，保持原 DOM、事件和编辑器选区，同时避开滚动容器的裁切。
  function syncPopups() {
    frame = 0
    const bounds = bar.getBoundingClientRect()
    const contentRight = Array.from(bar.children).reduce((right, child) => {
      if (!(child instanceof HTMLElement) || !child.getClientRects().length) return right
      return Math.max(right, child.getBoundingClientRect().right + (parseFloat(getComputedStyle(child).marginRight) || 0))
    }, bounds.left - bar.scrollLeft)
    const tail = contentRight + bar.scrollLeft - bounds.left > bar.clientWidth + 1 ? `${bar.clientWidth * .2}px` : '0px'
    if (bar.style.getPropertyValue('--toolbar-scroll-tail') !== tail) bar.style.setProperty('--toolbar-scroll-tail', tail)
    // 原工具提示用伪元素绘制，会被滚动视口裁掉；保留原生悬停提示和无障碍名称。
    for (const button of bar.querySelectorAll<HTMLButtonElement>('button[data-tooltip]')) {
      const label = button.dataset.tooltip
      if (label && !button.title) button.title = label
      if (label && !button.hasAttribute('aria-label')) button.setAttribute('aria-label', label)
    }
    for (const popup of bar.querySelectorAll<HTMLElement>(popupSelector)) {
      if (getComputedStyle(popup).display === 'none') {
        if (popup.matches(':popover-open')) popup.hidePopover()
        continue
      }
      const anchor = popup.closest('.w-e-bar-item')?.getBoundingClientRect()
      if (!anchor) continue
      if (!popups.has(popup)) popups.set(popup, popup.getAttribute('style'))
      if ('showPopover' in popup && !popup.matches(':popover-open')) {
        popup.setAttribute('popover', 'manual')
        popup.showPopover()
      }
      const width = popup.getBoundingClientRect().width
      const styles = {
        position: 'fixed', margin: '0px', right: 'auto', bottom: 'auto',
        left: `${Math.max(8, Math.min(anchor.left, window.innerWidth - width - 8))}px`,
        top: `${anchor.bottom}px`,
        maxHeight: `${Math.max(80, window.innerHeight - anchor.bottom - 8)}px`,
        maxWidth: 'calc(100vw - 16px)',
        visibility: anchor.right > bounds.left && anchor.left < bounds.right ? 'visible' : 'hidden',
      }
      for (const [key, value] of Object.entries(styles)) {
        const name = key as keyof typeof styles
        if (popup.style[name] !== value) popup.style[name] = value
      }
    }
  }
  function schedule() { if (!frame) frame = requestAnimationFrame(syncPopups) }
  function onScroll() {
    // Focus/scrollIntoView can still scroll an overflow-hidden axis. Menus live
    // in the top layer; the toolbar itself must always stay on its one row.
    if (bar.scrollTop) bar.scrollTop = 0
    schedule()
  }

  const observer = new MutationObserver(schedule)
  const resize = new ResizeObserver(schedule)
  observer.observe(bar, { childList: true, subtree: true, attributes: true, attributeFilter: ['style', 'class'] })
  resize.observe(bar)
  bar.addEventListener('wheel', wheel, { passive: false })
  bar.addEventListener('scroll', onScroll)
  for (const name of ['pointerover', 'pointerleave', 'click']) bar.addEventListener(name, schedule)
  window.addEventListener('resize', schedule)
  window.addEventListener('scroll', schedule, true)
  schedule()
  return () => {
    observer.disconnect()
    resize.disconnect()
    cancelAnimationFrame(frame)
    bar.removeEventListener('wheel', wheel)
    bar.removeEventListener('scroll', onScroll)
    for (const name of ['pointerover', 'pointerleave', 'click']) bar.removeEventListener(name, schedule)
    window.removeEventListener('resize', schedule)
    window.removeEventListener('scroll', schedule, true)
    bar.style.removeProperty('--toolbar-scroll-tail')
    for (const [popup, style] of popups) {
      if (popup.matches(':popover-open')) popup.hidePopover()
      popup.removeAttribute('popover')
      if (style == null) popup.removeAttribute('style')
      else popup.setAttribute('style', style)
    }
  }
}
