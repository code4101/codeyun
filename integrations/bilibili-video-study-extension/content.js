(() => {
  if (globalThis.__codeyunBiliTranscriptInstalled) return
  globalThis.__codeyunBiliTranscriptInstalled = true

  const CHANNEL = 'codeyun.bilibili.panel'
  const VERSION = 1
  const DEFAULT_BASE_URL = 'http://localhost:5173'
  const HOST_ID = 'codeyun-bilibili-transcript-host'
  const PANEL_PATH = 'bilibili-panel/'
  const DOCK_CLASS = 'codeyun-bili-sidebar-open'
  const PAGE_STYLE_ID = 'codeyun-bili-sidebar-style'
  const PLAYBACK_EVENTS = ['timeupdate', 'seeking', 'seeked', 'play', 'pause', 'loadedmetadata', 'durationchange']

  let codeyunBaseUrl = DEFAULT_BASE_URL
  let videoId = ''
  let panelVideoId = ''
  let frameReady = false
  let boundVideo = null
  let lastTimeSent = 0
  let iframe = null
  let shell = null
  let videoIdLabel = null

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
    .frame { flex: 1; width: 100%; min-height: 0; display: block; border: 0; background: #fff; }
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
  `

  const PAGE_STYLE = `
    html.${DOCK_CLASS} { --codeyun-bili-sidebar-width: 440px; }
    @media (max-width: 1600px) { html.${DOCK_CLASS} { --codeyun-bili-sidebar-width: 400px; } }
    @media (max-width: 1280px) { html.${DOCK_CLASS} { --codeyun-bili-sidebar-width: 360px; } }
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
      html.${DOCK_CLASS} .right-container { display: none !important; }
    }
  `

  function ensurePageStyle() {
    if (document.getElementById(PAGE_STYLE_ID)) return
    const style = document.createElement('style')
    style.id = PAGE_STYLE_ID
    style.textContent = PAGE_STYLE
    ;(document.head || document.documentElement).appendChild(style)
  }

  function syncDock() {
    const open = Boolean(videoId && shell && shell.dataset.open === 'true')
    document.documentElement.classList.toggle(DOCK_CLASS, open)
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
      <div class="shell" data-open="true">
        <section class="panel" aria-label="CodeYun 视频字幕">
          <header class="header">
            <span class="title">视频字幕</span>
            <span class="video-id"></span>
            <button type="button" class="close" title="收起字幕" aria-label="收起字幕面板">×</button>
          </header>
          <iframe class="frame" title="CodeYun 字幕" allow="clipboard-read; clipboard-write"></iframe>
        </section>
        <button type="button" class="tab" title="展开字幕面板">字幕</button>
      </div>`
    shell = shadow.querySelector('.shell')
    videoIdLabel = shadow.querySelector('.video-id')
    iframe = shadow.querySelector('.frame')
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
    setFrameSource()
    syncDock()
  }

  function updateVideoId(nextId) {
    if (nextId === videoId) return
    videoId = nextId
    if (!videoId) {
      host.style.display = 'none'
      bindVideoElement(null)
      syncDock()
      return
    }
    host.style.display = ''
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
    }
  }

  function sync() {
    if (!host.isConnected) document.documentElement.appendChild(host)
    updateVideoId(readVideoId())
    if (!videoId) return
    bindVideoElement(findVideoElement())
  }

  async function start() {
    try {
      const stored = await chrome.storage.local.get({ codeyunBaseUrl: DEFAULT_BASE_URL })
      codeyunBaseUrl = normalizeBaseUrl(stored.codeyunBaseUrl)
    } catch {
      codeyunBaseUrl = DEFAULT_BASE_URL
    }
    ensurePageStyle()
    document.documentElement.appendChild(host)
    window.addEventListener('message', onWindowMessage)
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== 'local' || !changes.codeyunBaseUrl) return
      codeyunBaseUrl = normalizeBaseUrl(changes.codeyunBaseUrl.newValue)
      if (iframe && videoId) setFrameSource()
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
    sync()
    setInterval(sync, 800)
  }

  void start()
})()
