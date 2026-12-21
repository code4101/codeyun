const DEFAULT_BASE_URL = 'http://localhost:5173'
const input = document.getElementById('baseUrl')
const status = document.getElementById('status')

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

chrome.storage.local.get({ codeyunBaseUrl: DEFAULT_BASE_URL }, ({ codeyunBaseUrl }) => {
  input.value = normalizeBaseUrl(codeyunBaseUrl)
})

document.getElementById('save').addEventListener('click', () => {
  const value = normalizeBaseUrl(input.value)
  input.value = value
  chrome.storage.local.set({ codeyunBaseUrl: value }, () => { status.textContent = '已保存，正在同步字幕面板。' })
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
