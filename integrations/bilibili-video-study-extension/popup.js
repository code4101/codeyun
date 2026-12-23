const DEFAULT_BASE_URL = 'http://localhost:5173'
const input = document.getElementById('baseUrl')
const status = document.getElementById('status')
const dockButtons = [...document.querySelectorAll('[data-dock]')]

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

function normalizeDock(value) {
  return value === 'bottom' ? 'bottom' : 'right'
}

function renderDock(value) {
  const dock = normalizeDock(value)
  for (const button of dockButtons) {
    const active = button.dataset.dock === dock
    button.classList.toggle('active', active)
    button.setAttribute('aria-pressed', active ? 'true' : 'false')
  }
}

chrome.storage.local.get({ codeyunBaseUrl: DEFAULT_BASE_URL, codeyunPanelDock: 'right' }, ({ codeyunBaseUrl, codeyunPanelDock }) => {
  input.value = normalizeBaseUrl(codeyunBaseUrl)
  renderDock(codeyunPanelDock)
})

document.getElementById('save').addEventListener('click', () => {
  const value = normalizeBaseUrl(input.value)
  input.value = value
  chrome.storage.local.set({ codeyunBaseUrl: value }, () => { status.textContent = '已保存，正在同步字幕面板。' })
})

for (const button of dockButtons) {
  button.addEventListener('click', () => {
    const dock = normalizeDock(button.dataset.dock)
    chrome.storage.local.set({ codeyunPanelDock: dock }, () => {
      renderDock(dock)
      status.textContent = dock === 'bottom' ? '字幕面板已停靠到视频下方。' : '字幕面板已停靠到视频右侧。'
    })
  })
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local' || !changes.codeyunPanelDock) return
  renderDock(changes.codeyunPanelDock.newValue)
})

document.getElementById('toggle').addEventListener('click', async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  if (!tab?.id) return
  try {
    const result = await chrome.tabs.sendMessage(tab.id, { type: 'codeyun-bilibili-toggle' })
    status.textContent = result?.open ? '字幕面板已展开。' : '字幕面板已收起。'
  } catch {
    status.textContent = '请先打开 B 站视频页。'
  }
})
