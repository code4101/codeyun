(() => {
  if (globalThis.__codeyunBiliTranscriptInstalled) return
  globalThis.__codeyunBiliTranscriptInstalled = true

  const CHANNEL = 'codeyun.bilibili.panel'
  const VERSION = 1
  const DEFAULT_BASE_URL = 'http://localhost:5173'
  const HOST_ID = 'codeyun-bilibili-transcript-host'
  const PANEL_PATH = 'bilibili-panel/'
  const DOCK_CLASS = 'codeyun-bili-sidebar-open'
  const RIGHT_EXPANDED_CLASS = 'codeyun-bili-right-expanded'
  const BOTTOM_CLASS = 'codeyun-bili-bottom-open'
  const BELOW_EXPANDED_CLASS = 'codeyun-bili-below-expanded'
  const RESIZING_CLASS = 'codeyun-bili-resizing'
  const RESIZING_Y_CLASS = 'codeyun-bili-resizing-y'
  const PAGE_STYLE_ID = 'codeyun-bili-sidebar-style'
  const PLAYBACK_EVENTS = ['timeupdate', 'seeking', 'seeked', 'play', 'pause', 'loadedmetadata', 'durationchange']
  const PANEL_MIN_WIDTH = 320
  const PANEL_MAX_WIDTH = 720
  const RIGHT_MIN_WIDTH = 280
  const RIGHT_MAX_WIDTH = 480
  const RIGHT_SNAP_WIDTH = 160
  const VIDEO_MIN_WIDTH = 480
  const DOCK_RIGHT = 'right'
  const DOCK_BOTTOM = 'bottom'
  const BOTTOM_MIN_HEIGHT = 240
  const BOTTOM_MAX_HEIGHT = 760
  const BOTTOM_DEFAULT_HEIGHT = 420

  let codeyunBaseUrl = DEFAULT_BASE_URL
  let videoId = ''
  let panelVideoId = ''
  let frameReady = false
  let boundVideo = null
  let lastTimeSent = 0
  let iframe = null
  let shell = null
  let videoIdLabel = null
  let panelElement = null
  let panelResize = null
  let rightHandle = null
  let dockSwitch = null
  let bottomHandle = null
  let hostStyleMode = ''
  let panelWidth = null
  let bottomHeight = null
  let dockMode = DOCK_RIGHT
  let belowExpanded = false
  let nativeRightWidth = 0
  let lastRightWidth = 0
  let rightLastDragEnd = 0
  let rightClickTimer = 0
  let bottomLastDragEnd = 0
  let bottomClickTimer = 0

  const host = document.createElement('div')
  host.id = HOST_ID
  host.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none;'
  const shadow = host.attachShadow({ mode: 'open' })

  const PANEL_CSS = `
    :host { all: initial; }
    * { box-sizing: border-box; }
    .shell { font: 13px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    .panel {
      position: fixed;
      top: 0;
      right: 0;
      bottom: 0;
      width: var(--codeyun-bili-sidebar-width, 440px);
      display: flex;
      flex-direction: column;
      overflow: hidden;
      border-left: 1px solid #dfe5ec;
      background: #fff;
      pointer-events: auto;
    }
    .shell[data-open="false"] .panel { display: none; }
    .header {
      flex: none;
      height: 44px;
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 0 8px 0 14px;
      border-bottom: 1px solid #e4e9ef;
      background: #f8fafc;
      color: #273447;
    }
    .title { flex: none; font-size: 13px; font-weight: 600; }
    .video-id {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      color: #657286;
      font: 11px/1.4 ui-monospace, SFMono-Regular, Consolas, monospace;
    }
    .close {
      flex: none;
      width: 28px;
      height: 28px;
      padding: 0;
      border: 0;
      border-radius: 6px;
      background: transparent;
      color: #657286;
      cursor: pointer;
      font-size: 20px;
      line-height: 1;
    }
    .close:hover { background: #eef2f6; color: #273447; }
    .dock-switch {
      flex: none;
      height: 28px;
      padding: 0 8px;
      border: 0;
      border-radius: 6px;
      background: transparent;
      color: #657286;
      cursor: pointer;
      font: 500 12px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    .dock-switch:hover { background: #eef2f6; color: #273447; }
    .dock-switch:focus { outline: 0; }
    .frame { flex: 1; width: 100%; min-height: 0; display: block; border: 0; background: #fff; }
    .panel-resize {
      position: fixed;
      top: 0;
      bottom: 0;
      right: calc(var(--codeyun-bili-sidebar-width, 440px) - 3px);
      width: 6px;
      z-index: 3;
      cursor: col-resize;
      touch-action: none;
      pointer-events: auto;
    }
    .panel-resize::after {
      content: '';
      position: absolute;
      top: 0;
      bottom: 0;
      left: 2px;
      width: 2px;
      background: transparent;
    }
    .panel-resize:is(:hover, :focus-visible, [data-dragging="true"])::after { background: #2368d1; opacity: .55; }
    .panel-resize:focus-visible { outline: 0; }
    .right-handle {
      position: fixed;
      top: 50%;
      right: calc(var(--codeyun-bili-sidebar-width, 440px) + 3px);
      transform: translateY(-50%);
      width: 16px;
      height: 64px;
      z-index: 4;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 1px solid #cfd9e4;
      border-right: 0;
      border-radius: 8px 0 0 8px;
      background: rgba(255, 255, 255, .96);
      box-shadow: 0 2px 8px rgba(15, 23, 42, .14);
      color: #657286;
      cursor: pointer;
      touch-action: none;
      pointer-events: auto;
      user-select: none;
      font: 600 16px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    .right-handle:is(:hover, :focus-visible, [data-dragging="true"]) {
      background: #eaf3ff;
      color: #1b5fc1;
    }
    .right-handle:focus { outline: 0; }
    .tab {
      position: fixed;
      top: 96px;
      right: 0;
      display: none;
      align-items: center;
      padding: 9px 12px 9px 14px;
      border: 1px solid rgba(15, 23, 42, .14);
      border-right: 0;
      border-radius: 10px 0 0 10px;
      background: #fff;
      color: #2368d1;
      box-shadow: 0 6px 20px rgba(15, 23, 42, .16);
      cursor: pointer;
      font: 600 13px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      pointer-events: auto;
    }
    .shell[data-open="false"] .tab { display: flex; }
    .shell[data-open="false"] .panel,
    .shell[data-open="false"] .panel-resize,
    .shell[data-open="false"] .right-handle { display: none; }
    .bottom-handle {
      position: absolute;
      left: 50%;
      bottom: -8px;
      transform: translateX(-50%);
      width: 96px;
      height: 16px;
      z-index: 4;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 1px solid #cfd9e4;
      border-top: 0;
      border-radius: 0 0 8px 8px;
      background: rgba(255, 255, 255, .96);
      box-shadow: 0 2px 8px rgba(15, 23, 42, .14);
      color: #657286;
      cursor: pointer;
      touch-action: none;
      pointer-events: auto;
      user-select: none;
      font: 600 12px/1 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    .bottom-handle:is(:hover, :focus-visible, [data-dragging="true"]) {
      background: #eaf3ff;
      color: #1b5fc1;
    }
    .bottom-handle:focus { outline: 0; }
    .shell[data-dock="right"] .bottom-handle { display: none; }
    .shell[data-dock="bottom"] {
      position: relative;
      display: block;
      width: 100%;
      pointer-events: auto;
    }
    .shell[data-dock="bottom"] .panel {
      position: relative;
      top: auto;
      right: auto;
      bottom: auto;
      left: auto;
      width: 100%;
      height: var(--codeyun-bili-bottom-height, 420px);
      border-left: 0;
      border-top: 1px solid #dfe5ec;
    }
    .shell[data-dock="bottom"] .panel-resize,
    .shell[data-dock="bottom"] .right-handle,
    .shell[data-dock="bottom"][data-open="false"] .bottom-handle { display: none; }
    .shell[data-dock="bottom"] .tab {
      position: static;
      justify-content: center;
      width: 100%;
      padding: 10px 12px;
      border: 0;
      border-top: 1px solid #dfe5ec;
      border-bottom: 1px solid #dfe5ec;
      border-radius: 0;
      box-shadow: none;
    }
    .shell[data-dock="bottom"][data-open="false"] .tab { display: flex; }
  `

  const PAGE_STYLE = `
    html.${DOCK_CLASS} {
      --codeyun-bili-sidebar-width: 440px;
      --codeyun-bili-right-width: 0px;
    }
    @media (max-width: 1600px) { html.${DOCK_CLASS} { --codeyun-bili-sidebar-width: 400px; } }
    @media (max-width: 1280px) { html.${DOCK_CLASS} { --codeyun-bili-sidebar-width: 360px; } }
    html.${RESIZING_CLASS}, html.${RESIZING_CLASS} * {
      cursor: col-resize !important;
      user-select: none !important;
    }
    html.${RESIZING_Y_CLASS}, html.${RESIZING_Y_CLASS} * {
      cursor: row-resize !important;
      user-select: none !important;
    }
    html.${BOTTOM_CLASS}:not(.${BELOW_EXPANDED_CLASS}) .left-container > :not(#viewbox_report):not(#playerWrap):not(#${HOST_ID}) {
      display: none !important;
    }
    html.${DOCK_CLASS} #app {
      width: calc(100% - var(--codeyun-bili-sidebar-width)) !important;
      max-width: calc(100% - var(--codeyun-bili-sidebar-width)) !important;
      min-width: 0 !important;
      margin-left: 0 !important;
      margin-right: 0 !important;
    }
    html.${DOCK_CLASS} .bili-header__menu {
      width: calc(100% - var(--codeyun-bili-sidebar-width)) !important;
      max-width: calc(100% - var(--codeyun-bili-sidebar-width)) !important;
      min-width: 0 !important;
    }
    html.${DOCK_CLASS} .center-search-container {
      min-width: 0 !important;
      margin-left: 16px !important;
      margin-right: 16px !important;
    }
    html.${DOCK_CLASS} .center-search__bar { width: 100% !important; min-width: 0 !important; }
    html.${DOCK_CLASS} .left-container {
      width: auto !important;
      min-width: 0 !important;
      flex: 1 1 0 !important;
    }
    html.${DOCK_CLASS} .right-container {
      width: var(--codeyun-bili-right-width) !important;
      min-width: 0 !important;
      max-width: var(--codeyun-bili-right-width) !important;
      flex: 0 0 var(--codeyun-bili-right-width) !important;
      margin-left: 16px !important;
    }
    html.${DOCK_CLASS} .right-container-inner { width: 100% !important; min-width: 0 !important; }
    html.${DOCK_CLASS}:not(.${RIGHT_EXPANDED_CLASS}) .right-container { display: none !important; }
    html.${DOCK_CLASS} #bilibili-player,
    html.${DOCK_CLASS} #playerWrap,
    html.${DOCK_CLASS} .bpx-docker,
    html.${DOCK_CLASS} .bpx-player-container,
    html.${DOCK_CLASS} .bpx-player-primary-area {
      width: 100% !important;
      max-width: 100% !important;
      height: auto !important;
    }
    html.${DOCK_CLASS} .bpx-player-video-area {
      width: 100% !important;
      height: auto !important;
      flex: 0 0 auto !important;
      aspect-ratio: 16 / 9;
    }
    html.${DOCK_CLASS} .bpx-player-video-perch,
    html.${DOCK_CLASS} .bpx-player-video-wrap { width: 100% !important; height: 100% !important; }
    html.${DOCK_CLASS} .fixed-sidenav-storage { right: var(--codeyun-bili-sidebar-width) !important; }
    @media (max-width: 1840px) {
      html.${DOCK_CLASS} .left-entry-main > .left-entry__item:nth-child(n+4) { display: none !important; }
    }
    @media (max-width: 1280px) {
      html.${DOCK_CLASS} .left-entry-main > .left-entry__item:nth-child(n+2) { display: none !important; }
    }
  `

  function ensurePageStyle() {
    if (document.getElementById(PAGE_STYLE_ID)) return
    const style = document.createElement('style')
    style.id = PAGE_STYLE_ID
    style.textContent = PAGE_STYLE
    ;(document.head || document.documentElement).appendChild(style)
  }

  function clampNumber(value, min, max) {
    return Math.min(Math.max(value, min), Math.max(min, max))
  }

  function defaultPanelWidth() {
    return window.innerWidth <= 1280 ? 360 : window.innerWidth <= 1600 ? 400 : 440
  }

  function defaultRightWidth() {
    return clampNumber(Math.round(window.innerWidth * 0.2), RIGHT_MIN_WIDTH, 350)
  }

  function normalizeStoredPanelWidth(value) {
    const numeric = Number(value)
    return Number.isFinite(numeric) && numeric >= PANEL_MIN_WIDTH
      ? clampNumber(Math.round(numeric), PANEL_MIN_WIDTH, PANEL_MAX_WIDTH)
      : null
  }

  function normalizeStoredBottomHeight(value) {
    const numeric = Number(value)
    return Number.isFinite(numeric) && numeric >= BOTTOM_MIN_HEIGHT
      ? clampNumber(Math.round(numeric), BOTTOM_MIN_HEIGHT, BOTTOM_MAX_HEIGHT)
      : null
  }

  function normalizeDock(value) {
    return value === DOCK_BOTTOM ? DOCK_BOTTOM : DOCK_RIGHT
  }

  function bottomMaxHeight() {
    return Math.max(BOTTOM_MIN_HEIGHT, Math.min(BOTTOM_MAX_HEIGHT, Math.floor(window.innerHeight - 120)))
  }

  function currentBottomHeight() {
    if (panelElement && dockMode === DOCK_BOTTOM) {
      const measured = panelElement.getBoundingClientRect().height
      if (measured > 0) return Math.round(measured)
    }
    const configured = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--codeyun-bili-bottom-height'))
    return Number.isFinite(configured) && configured > 0 ? Math.round(configured) : BOTTOM_DEFAULT_HEIGHT
  }

  function applyBottomHeight(height) {
    bottomHeight = height == null ? null : Math.round(height)
    const root = document.documentElement
    if (bottomHeight == null) root.style.removeProperty('--codeyun-bili-bottom-height')
    else root.style.setProperty('--codeyun-bili-bottom-height', `${bottomHeight}px`)
    syncAria()
  }

  function persistBottomHeight() {
    try { void chrome.storage.local.set({ codeyunBottomPanelHeight: bottomHeight }) } catch { /* Storage is optional. */ }
  }

  function persistDockMode() {
    try { void chrome.storage.local.set({ codeyunPanelDock: dockMode }) } catch { /* Storage is optional. */ }
  }

  function setDockMode(value, persist = false) {
    const mode = normalizeDock(value)
    if (mode === dockMode) {
      if (persist) persistDockMode()
      return
    }
    dockMode = mode
    belowExpanded = false
    if (persist) persistDockMode()
    syncDock()
  }

  function toggleBelow() {
    belowExpanded = !belowExpanded
    syncDock()
  }

  function currentPanelWidth() {
    if (panelElement) {
      const measured = panelElement.getBoundingClientRect().width
      if (measured > 0) return Math.round(measured)
    }
    const configured = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--codeyun-bili-sidebar-width'))
    return Number.isFinite(configured) && configured > 0 ? Math.round(configured) : defaultPanelWidth()
  }

  function panelMaxWidth() {
    const rightSpace = nativeRightWidth > 0 ? nativeRightWidth + 16 : 0
    return Math.max(PANEL_MIN_WIDTH, Math.min(PANEL_MAX_WIDTH, Math.floor(window.innerWidth - rightSpace - 20 - VIDEO_MIN_WIDTH)))
  }

  function rightMaxWidth() {
    return Math.max(RIGHT_MIN_WIDTH, Math.min(RIGHT_MAX_WIDTH, Math.floor(window.innerWidth - currentPanelWidth() - 20 - 16 - VIDEO_MIN_WIDTH)))
  }

  function applyPanelWidth(width) {
    panelWidth = width == null ? null : Math.round(width)
    const root = document.documentElement
    if (panelWidth == null) root.style.removeProperty('--codeyun-bili-sidebar-width')
    else root.style.setProperty('--codeyun-bili-sidebar-width', `${panelWidth}px`)
    syncAria()
  }

  function applyNativeRightWidth(width) {
    nativeRightWidth = Math.max(0, Math.round(width))
    const root = document.documentElement
    if (nativeRightWidth > 0) root.style.setProperty('--codeyun-bili-right-width', `${nativeRightWidth}px`)
    else root.style.removeProperty('--codeyun-bili-right-width')
    syncDock()
  }

  function persistPanelWidth() {
    try { void chrome.storage.local.set({ codeyunPanelWidth: panelWidth }) } catch { /* Storage is optional. */ }
  }

  function syncAria() {
    if (panelResize) {
      const max = panelMaxWidth()
      const width = clampNumber(currentPanelWidth(), PANEL_MIN_WIDTH, max)
      panelResize.setAttribute('aria-valuenow', String(width))
      panelResize.setAttribute('aria-valuemin', String(PANEL_MIN_WIDTH))
      panelResize.setAttribute('aria-valuemax', String(Math.round(max)))
    }
    if (rightHandle) {
      const expanded = nativeRightWidth > 0
      rightHandle.textContent = expanded ? '›' : '‹'
      rightHandle.setAttribute('aria-valuenow', String(nativeRightWidth))
      rightHandle.setAttribute('aria-valuemin', '0')
      rightHandle.setAttribute('aria-valuemax', String(Math.round(rightMaxWidth())))
      rightHandle.setAttribute('aria-expanded', expanded ? 'true' : 'false')
      const label = expanded ? '向右拖动调宽，向左拖动收起 B 站右栏（双击恢复默认宽度）' : '向右拖动或单击展开 B 站右栏'
      rightHandle.title = label
      rightHandle.setAttribute('aria-label', label)
    }
    if (dockSwitch) {
      const bottom = dockMode === DOCK_BOTTOM
      const label = bottom ? '停靠到视频右侧' : '停靠到视频下方'
      dockSwitch.textContent = bottom ? '右侧' : '下方'
      dockSwitch.title = label
      dockSwitch.setAttribute('aria-label', label)
    }
    if (bottomHandle) {
      const expanded = belowExpanded
      bottomHandle.textContent = expanded ? '⌃' : '⌄'
      bottomHandle.setAttribute('aria-valuenow', String(Math.round(currentBottomHeight())))
      bottomHandle.setAttribute('aria-valuemin', String(BOTTOM_MIN_HEIGHT))
      bottomHandle.setAttribute('aria-valuemax', String(Math.round(bottomMaxHeight())))
      bottomHandle.setAttribute('aria-expanded', expanded ? 'true' : 'false')
      const label = expanded ? '折叠 B 站视频下方内容（双击恢复默认高度）' : '展开 B 站视频下方内容（拖动调整字幕高度）'
      bottomHandle.title = label
      bottomHandle.setAttribute('aria-label', label)
    }
  }

  function setHostStyle(style) {
    if (hostStyleMode === style) return
    hostStyleMode = style
    host.style.cssText = style
  }

  function mountHost() {
    if (!videoId) {
      setHostStyle('display:none;')
      if (host.parentNode !== document.documentElement) document.documentElement.appendChild(host)
      return
    }
    if (dockMode !== DOCK_BOTTOM) {
      setHostStyle('position:fixed;inset:0;z-index:2147483647;pointer-events:none;')
      if (host.parentNode !== document.documentElement) document.documentElement.appendChild(host)
      return
    }
    const playerWrap = document.getElementById('playerWrap')
    const left = playerWrap?.parentElement
    if (!playerWrap || !left) {
      setHostStyle('display:none;')
      if (host.parentNode !== document.documentElement) document.documentElement.appendChild(host)
      return
    }
    setHostStyle('display:block;width:100%;position:relative;pointer-events:auto;')
    if (playerWrap.nextSibling !== host) playerWrap.after(host)
  }

  function syncDock() {
    const open = Boolean(videoId && shell && shell.dataset.open === 'true')
    const bottom = dockMode === DOCK_BOTTOM
    const root = document.documentElement
    if (shell) shell.dataset.dock = bottom ? DOCK_BOTTOM : DOCK_RIGHT
    root.classList.toggle(DOCK_CLASS, open && !bottom)
    root.classList.toggle(RIGHT_EXPANDED_CLASS, open && !bottom && nativeRightWidth > 0)
    root.classList.toggle(BOTTOM_CLASS, open && bottom)
    root.classList.toggle(BELOW_EXPANDED_CLASS, open && bottom && belowExpanded)
    mountHost()
    syncAria()
  }

  function beginResizeDrag(target, event, axis, onMove, onEnd) {
    if (event.button !== 0) return
    event.preventDefault()
    event.stopPropagation()
    try { target.focus({ preventScroll: true }) } catch { /* Focus is optional. */ }
    const pointerId = event.pointerId
    const start = axis === 'y' ? event.clientY : event.clientX
    let last = start
    const resizingClass = axis === 'y' ? RESIZING_Y_CLASS : RESIZING_CLASS
    target.setAttribute('data-dragging', 'true')
    target.setPointerCapture(pointerId)
    document.documentElement.classList.add(resizingClass)
    if (iframe) iframe.style.pointerEvents = 'none'
    function move(next) {
      if (next.pointerId !== pointerId) return
      last = axis === 'y' ? next.clientY : next.clientX
      onMove(last - start)
    }
    function finish(next) {
      if (next && next.pointerId !== pointerId) return
      target.removeEventListener('pointermove', move)
      target.removeEventListener('pointerup', finish)
      target.removeEventListener('pointercancel', finish)
      target.removeEventListener('lostpointercapture', finish)
      target.removeAttribute('data-dragging')
      document.documentElement.classList.remove(resizingClass)
      if (iframe) iframe.style.pointerEvents = ''
      if (target.hasPointerCapture(pointerId)) target.releasePointerCapture(pointerId)
      onEnd(last - start, Math.abs(last - start) >= 3)
    }
    target.addEventListener('pointermove', move)
    target.addEventListener('pointerup', finish)
    target.addEventListener('pointercancel', finish)
    target.addEventListener('lostpointercapture', finish)
  }

  function beginHorizontalDrag(target, event, onMove, onEnd) {
    beginResizeDrag(target, event, 'x', onMove, onEnd)
  }

  function beginVerticalDrag(target, event, onMove, onEnd) {
    beginResizeDrag(target, event, 'y', onMove, onEnd)
  }

  function startPanelResize(event) {
    if (!panelResize) return
    const startWidth = currentPanelWidth()
    beginHorizontalDrag(panelResize, event, (delta) => {
      applyPanelWidth(clampNumber(startWidth - delta, PANEL_MIN_WIDTH, panelMaxWidth()))
    }, (_delta, moved) => {
      if (!moved) { syncAria(); return }
      applyPanelWidth(clampNumber(currentPanelWidth(), PANEL_MIN_WIDTH, panelMaxWidth()))
      persistPanelWidth()
    })
  }

  function openNativeRight(width) {
    const next = clampNumber(Math.round(width || defaultRightWidth()), RIGHT_MIN_WIDTH, rightMaxWidth())
    lastRightWidth = next
    applyNativeRightWidth(next)
  }

  function toggleNativeRight() {
    if (nativeRightWidth > 0) applyNativeRightWidth(0)
    else openNativeRight(lastRightWidth > 0 ? lastRightWidth : defaultRightWidth())
  }

  function startRightResize(event) {
    if (!rightHandle) return
    const startWidth = nativeRightWidth
    beginHorizontalDrag(rightHandle, event, (delta) => {
      applyNativeRightWidth(clampNumber(startWidth + delta, 0, rightMaxWidth()))
    }, (delta, moved) => {
      if (!moved) return
      rightLastDragEnd = performance.now()
      const next = clampNumber(startWidth + delta, 0, rightMaxWidth())
      if (next < RIGHT_SNAP_WIDTH) applyNativeRightWidth(0)
      else openNativeRight(Math.max(next, RIGHT_MIN_WIDTH))
    })
  }

  function startBottomResize(event) {
    if (!bottomHandle) return
    const startHeight = currentBottomHeight()
    beginVerticalDrag(bottomHandle, event, (delta) => {
      applyBottomHeight(clampNumber(startHeight + delta, BOTTOM_MIN_HEIGHT, bottomMaxHeight()))
    }, (delta, moved) => {
      if (!moved) return
      bottomLastDragEnd = performance.now()
      applyBottomHeight(clampNumber(startHeight + delta, BOTTOM_MIN_HEIGHT, bottomMaxHeight()))
      persistBottomHeight()
    })
  }

  function normalizeBaseUrl(value) {
    const raw = String(value || '').trim() || DEFAULT_BASE_URL
    try {
      const url = new URL(/^[a-z]+:\/\//i.test(raw) ? raw : `http://${raw}`)
      if (url.protocol !== 'http:' && url.protocol !== 'https:') return DEFAULT_BASE_URL
      url.search = ''
      url.hash = ''
      return url.toString().replace(/\/+$/, '')
    } catch {
      return DEFAULT_BASE_URL
    }
  }

  function codeyunOrigin() {
    try { return new URL(codeyunBaseUrl).origin } catch { return new URL(DEFAULT_BASE_URL).origin }
  }

  function readVideoId() {
    const direct = location.pathname.match(/\/video\/(BV[0-9A-Za-z]{10})/i)
    if (direct) return `BV${direct[1].slice(2)}`
    const canonical = document.querySelector('link[rel="canonical"]')?.href || ''
    const alternate = canonical.match(/\/video\/(BV[0-9A-Za-z]{10})/i)
    return alternate ? `BV${alternate[1].slice(2)}` : ''
  }

  function findVideoElement() {
    let best = null
    let bestArea = 0
    for (const element of document.querySelectorAll('video')) {
      const bounds = element.getBoundingClientRect()
      if (bounds.width < 120 || bounds.height < 80) continue
      const area = bounds.width * bounds.height
      if (area > bestArea) { best = element; bestArea = area }
    }
    return best || document.querySelector('video')
  }

  function currentVideoTime() {
    return boundVideo && Number.isFinite(boundVideo.currentTime) ? boundVideo.currentTime : 0
  }

  function captureCurrentFrame() {
    const element = boundVideo || findVideoElement()
    if (!element || element.readyState < 2 || element.videoWidth <= 0 || element.videoHeight <= 0) {
      return { error: '视频画面尚未加载，请开始播放后再试' }
    }
    const ratio = Math.min(1, 1280 / element.videoWidth)
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(element.videoWidth * ratio))
    canvas.height = Math.max(1, Math.round(element.videoHeight * ratio))
    const context = canvas.getContext('2d')
    if (!context) return { error: '保存画面失败，请稍后重试' }
    try {
      context.drawImage(element, 0, 0, canvas.width, canvas.height)
      return {
        time: Number.isFinite(element.currentTime) ? Math.max(0, element.currentTime) : currentVideoTime(),
        image: canvas.toDataURL('image/jpeg', .85),
      }
    } catch (error) {
      const blocked = Boolean(error) && (error.name === 'SecurityError' || /tainted/i.test(String(error.message || '')))
      return { error: blocked ? '当前视频来源不允许截取画面，请切换可用播放源后重试' : '保存画面失败，请稍后重试' }
    }
  }

  function postToPanel(message) {
    if (!iframe || !frameReady || !iframe.contentWindow) return
    iframe.contentWindow.postMessage({ channel: CHANNEL, version: VERSION, ...message }, codeyunOrigin())
  }

  function sendTime(force = false) {
    if (!boundVideo || !videoId) return
    const now = performance.now()
    if (!force && now - lastTimeSent < 120) return
    lastTimeSent = now
    postToPanel({ type: 'time', time: currentVideoTime(), paused: boundVideo.paused })
  }

  function postState() {
    if (!videoId) return
    postToPanel({
      type: 'state',
      videoId,
      time: currentVideoTime(),
      paused: boundVideo ? boundVideo.paused : true,
    })
  }

  function onPlaybackEvent(event) {
    sendTime(event.type !== 'timeupdate')
  }

  function bindVideoElement(next) {
    if (boundVideo === next) return
    if (boundVideo) {
      for (const type of PLAYBACK_EVENTS) boundVideo.removeEventListener(type, onPlaybackEvent)
    }
    boundVideo = next
    if (!boundVideo) return
    for (const type of PLAYBACK_EVENTS) boundVideo.addEventListener(type, onPlaybackEvent, { passive: true })
    sendTime(true)
  }

  function seekVideo(seconds) {
    let attempts = 0
    function apply() {
      const element = findVideoElement()
      if (!element || element.readyState < 1) {
        if (++attempts <= 16) setTimeout(apply, 250)
        return
      }
      bindVideoElement(element)
      const duration = Number.isFinite(element.duration) && element.duration > 0 ? element.duration : Infinity
      element.currentTime = Math.max(0, Math.min(Number(seconds) || 0, duration))
      if (element.paused) void element.play().catch(() => {})
      sendTime(true)
    }
    apply()
  }

  function setFrameSource() {
    if (!iframe || !videoId) return
    frameReady = false
    const url = new URL(PANEL_PATH, `${codeyunBaseUrl}/`)
    url.searchParams.set('video', videoId)
    url.searchParams.set('hostOrigin', location.origin)
    panelVideoId = videoId
    iframe.src = url.toString()
  }

  function createPanel() {
    if (iframe) return
    shadow.innerHTML = `<style>${PANEL_CSS}</style>
      <div class="shell" data-dock="${dockMode}" data-open="true">
        <section class="panel" aria-label="CodeYun 视频字幕">
          <header class="header">
            <span class="title">视频字幕</span>
            <span class="video-id"></span>
            <button type="button" class="dock-switch" title="停靠到视频下方" aria-label="停靠到视频下方">下方</button>
            <button type="button" class="close" title="收起字幕" aria-label="收起字幕面板">×</button>
          </header>
          <iframe class="frame" title="CodeYun 字幕" allow="clipboard-read; clipboard-write"></iframe>
        </section>
        <div class="panel-resize" role="separator" aria-label="调整字幕面板宽度" aria-orientation="vertical" aria-valuemin="${PANEL_MIN_WIDTH}" aria-valuemax="${PANEL_MAX_WIDTH}" aria-valuenow="440" tabindex="0" title="拖动调整字幕面板宽度，双击恢复默认"></div>
        <div class="right-handle" role="separator" aria-label="拖动或单击展开 B 站右栏" aria-orientation="vertical" aria-valuemin="0" aria-valuemax="${RIGHT_MAX_WIDTH}" aria-valuenow="0" aria-expanded="false" tabindex="0" title="拖动或单击展开 B 站右栏">‹</div>
        <div class="bottom-handle" role="separator" aria-label="调整字幕高度或展开 B 站视频下方内容" aria-orientation="horizontal" aria-valuemin="${BOTTOM_MIN_HEIGHT}" aria-valuemax="${BOTTOM_MAX_HEIGHT}" aria-valuenow="${BOTTOM_DEFAULT_HEIGHT}" aria-expanded="false" tabindex="0" title="调整字幕高度或展开 B 站视频下方内容">⌄</div>
        <button type="button" class="tab" title="展开字幕面板">字幕</button>
      </div>`
    shell = shadow.querySelector('.shell')
    videoIdLabel = shadow.querySelector('.video-id')
    iframe = shadow.querySelector('.frame')
    panelElement = shadow.querySelector('.panel')
    panelResize = shadow.querySelector('.panel-resize')
    rightHandle = shadow.querySelector('.right-handle')
    dockSwitch = shadow.querySelector('.dock-switch')
    bottomHandle = shadow.querySelector('.bottom-handle')
    panelResize.addEventListener('pointerdown', startPanelResize)
    panelResize.addEventListener('dblclick', (event) => {
      event.preventDefault()
      applyPanelWidth(null)
      persistPanelWidth()
    })
    panelResize.addEventListener('keydown', (event) => {
      const step = event.shiftKey ? 48 : 20
      if (event.key === 'Home' || event.key === 'Enter') {
        event.preventDefault()
        applyPanelWidth(null)
        persistPanelWidth()
        return
      }
      const delta = event.key === 'ArrowLeft' ? step : event.key === 'ArrowRight' ? -step : 0
      if (!delta) return
      event.preventDefault()
      applyPanelWidth(clampNumber(currentPanelWidth() + delta, PANEL_MIN_WIDTH, panelMaxWidth()))
      persistPanelWidth()
    })
    rightHandle.addEventListener('pointerdown', startRightResize)
    rightHandle.addEventListener('click', (event) => {
      if (rightLastDragEnd && performance.now() - rightLastDragEnd < 250) return
      clearTimeout(rightClickTimer)
      if (event.detail > 1) return
      rightClickTimer = setTimeout(toggleNativeRight, 180)
    })
    rightHandle.addEventListener('dblclick', (event) => {
      event.preventDefault()
      clearTimeout(rightClickTimer)
      openNativeRight(defaultRightWidth())
    })
    rightHandle.addEventListener('keydown', (event) => {
      const step = event.shiftKey ? 40 : 20
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault()
        toggleNativeRight()
        return
      }
      if (event.key === 'Home') {
        event.preventDefault()
        openNativeRight(defaultRightWidth())
        return
      }
      if (event.key === 'ArrowRight') {
        event.preventDefault()
        if (nativeRightWidth === 0) openNativeRight(lastRightWidth > 0 ? lastRightWidth : defaultRightWidth())
        else openNativeRight(nativeRightWidth + step)
        return
      }
      if (event.key === 'ArrowLeft') {
        event.preventDefault()
        if (nativeRightWidth === 0) return
        const next = nativeRightWidth - step
        if (next < RIGHT_MIN_WIDTH) applyNativeRightWidth(0)
        else openNativeRight(next)
      }
    })
    dockSwitch.addEventListener('click', () => {
      setDockMode(dockMode === DOCK_BOTTOM ? DOCK_RIGHT : DOCK_BOTTOM, true)
    })
    bottomHandle.addEventListener('pointerdown', startBottomResize)
    bottomHandle.addEventListener('click', (event) => {
      if (bottomLastDragEnd && performance.now() - bottomLastDragEnd < 250) return
      clearTimeout(bottomClickTimer)
      if (event.detail > 1) return
      bottomClickTimer = setTimeout(toggleBelow, 180)
    })
    bottomHandle.addEventListener('dblclick', (event) => {
      event.preventDefault()
      clearTimeout(bottomClickTimer)
      applyBottomHeight(null)
      persistBottomHeight()
    })
    bottomHandle.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault()
        toggleBelow()
        return
      }
      if (event.key === 'Home') {
        event.preventDefault()
        applyBottomHeight(null)
        persistBottomHeight()
        return
      }
      const step = event.shiftKey ? 48 : 20
      if (event.key === 'ArrowDown') {
        event.preventDefault()
        applyBottomHeight(clampNumber(currentBottomHeight() + step, BOTTOM_MIN_HEIGHT, bottomMaxHeight()))
        persistBottomHeight()
        return
      }
      if (event.key === 'ArrowUp') {
        event.preventDefault()
        applyBottomHeight(clampNumber(currentBottomHeight() - step, BOTTOM_MIN_HEIGHT, bottomMaxHeight()))
        persistBottomHeight()
      }
    })
    shadow.querySelector('.close').addEventListener('click', () => {
      shell.dataset.open = 'false'
      syncDock()
    })
    shadow.querySelector('.tab').addEventListener('click', () => {
      shell.dataset.open = 'true'
      syncDock()
      postState()
      sendTime(true)
    })
    if (panelWidth != null) applyPanelWidth(clampNumber(panelWidth, PANEL_MIN_WIDTH, panelMaxWidth()))
    if (bottomHeight != null) applyBottomHeight(clampNumber(bottomHeight, BOTTOM_MIN_HEIGHT, bottomMaxHeight()))
    setFrameSource()
    syncDock()
  }

  function updateVideoId(nextId) {
    if (nextId === videoId) return
    videoId = nextId
    belowExpanded = false
    if (!videoId) {
      bindVideoElement(null)
      syncDock()
      return
    }
    if (!iframe) createPanel()
    else if (frameReady && panelVideoId === videoId) postState()
    else if (frameReady) {
      postToPanel({ type: 'video', videoId })
      panelVideoId = videoId
      setTimeout(() => { postState(); sendTime(true) }, 0)
    } else setFrameSource()
    if (videoIdLabel) videoIdLabel.textContent = videoId
    syncDock()
  }

  function onWindowMessage(event) {
    if (!iframe || event.source !== iframe.contentWindow) return
    if (event.origin !== codeyunOrigin()) return
    const message = event.data
    if (!message || typeof message !== 'object' || message.channel !== CHANNEL || message.version !== VERSION) return
    if (message.type === 'ready') {
      frameReady = true
      postState()
      sendTime(true)
    } else if (message.type === 'request-state') {
      postState()
      sendTime(true)
    } else if (message.type === 'seek' && typeof message.time === 'number' && Number.isFinite(message.time)) {
      seekVideo(message.time)
    } else if (message.type === 'capture-frame' && typeof message.requestId === 'string'
      && message.requestId.length > 0 && message.requestId.length <= 80) {
      const captured = captureCurrentFrame()
      if (captured.error) postToPanel({ type: 'frame-error', requestId: message.requestId, message: captured.error })
      else postToPanel({ type: 'frame', requestId: message.requestId, time: captured.time, image: captured.image })
    }
  }

  function sync() {
    updateVideoId(readVideoId())
    if (videoId) bindVideoElement(findVideoElement())
    mountHost()
  }

  async function start() {
    try {
      const stored = await chrome.storage.local.get({
        codeyunBaseUrl: DEFAULT_BASE_URL,
        codeyunPanelWidth: null,
        codeyunPanelDock: DOCK_RIGHT,
        codeyunBottomPanelHeight: null,
      })
      codeyunBaseUrl = normalizeBaseUrl(stored.codeyunBaseUrl)
      panelWidth = normalizeStoredPanelWidth(stored.codeyunPanelWidth)
      dockMode = normalizeDock(stored.codeyunPanelDock)
      bottomHeight = normalizeStoredBottomHeight(stored.codeyunBottomPanelHeight)
    } catch {
      codeyunBaseUrl = DEFAULT_BASE_URL
    }
    ensurePageStyle()
    if (panelWidth != null) applyPanelWidth(panelWidth)
    if (bottomHeight != null) applyBottomHeight(bottomHeight)
    document.documentElement.appendChild(host)
    window.addEventListener('message', onWindowMessage)
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== 'local') return
      if (changes.codeyunBaseUrl) {
        codeyunBaseUrl = normalizeBaseUrl(changes.codeyunBaseUrl.newValue)
        if (iframe && videoId) setFrameSource()
      }
      if (changes.codeyunPanelWidth) {
        applyPanelWidth(normalizeStoredPanelWidth(changes.codeyunPanelWidth.newValue))
      }
      if (changes.codeyunPanelDock) {
        setDockMode(changes.codeyunPanelDock.newValue, false)
      }
      if (changes.codeyunBottomPanelHeight) {
        applyBottomHeight(normalizeStoredBottomHeight(changes.codeyunBottomPanelHeight.newValue))
      }
    })
    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
      if (message?.type !== 'codeyun-bilibili-toggle') return
      if (!shell) { sendResponse({ open: false }); return }
      const open = shell.dataset.open !== 'true'
      shell.dataset.open = open ? 'true' : 'false'
      syncDock()
      if (open) { postState(); sendTime(true) }
      sendResponse({ open })
    })
    window.addEventListener('popstate', sync)
    window.addEventListener('hashchange', sync)
    window.addEventListener('resize', () => {
      if (panelWidth != null) {
        const fitted = clampNumber(panelWidth, PANEL_MIN_WIDTH, panelMaxWidth())
        if (fitted !== panelWidth) applyPanelWidth(fitted)
      }
      if (nativeRightWidth > 0) {
        const fitted = clampNumber(nativeRightWidth, RIGHT_MIN_WIDTH, rightMaxWidth())
        if (fitted !== nativeRightWidth) applyNativeRightWidth(fitted)
      }
      if (bottomHeight != null) {
        const fitted = clampNumber(bottomHeight, BOTTOM_MIN_HEIGHT, bottomMaxHeight())
        if (fitted !== bottomHeight) applyBottomHeight(fitted)
      }
      syncDock()
    })
    sync()
    setInterval(sync, 800)
  }

  void start()
})()
