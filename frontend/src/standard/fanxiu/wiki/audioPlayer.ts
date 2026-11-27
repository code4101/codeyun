import type { FanxiuWwiseMp3ManifestRow } from '@/api/fanxiu/wiki'

export function getAudioAssetKey(item: FanxiuWwiseMp3ManifestRow | null | undefined) {
  return String(item?.relative_mp3_path || `${item?.source_bank || ''}:${item?.wem_id || ''}:${item?.entry_index || ''}`)
}

export function formatByteSize(value: string | number | null | undefined) {
  const bytes = Number(value)
  if (!Number.isFinite(bytes) || bytes <= 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

export function formatAudioDuration(value: string | number | null | undefined) {
  const seconds = Number(value)
  if (!Number.isFinite(seconds) || seconds < 0) return ''
  const minutes = Math.floor(seconds / 60)
  const rest = seconds - minutes * 60
  if (minutes <= 0) return `${rest.toFixed(rest >= 10 ? 1 : 2)}s`
  return `${minutes}:${String(Math.floor(rest)).padStart(2, '0')}`
}

export function getAudioAssetTitle(item: FanxiuWwiseMp3ManifestRow | null | undefined) {
  if (!item) return ''
  const bank = String(item.source_bank || '').split(/[\\/]/).pop()?.replace(/\.bnk$/i, '') || 'audio'
  return `${bank} / ${item.wem_id || item.entry_index || 'wem'}`
}

export function getAudioAssetMeta(item: FanxiuWwiseMp3ManifestRow | null | undefined) {
  if (!item) return ''
  return [
    item.kind || 'audio',
    formatAudioDuration(item.duration_seconds),
    item.sample_rate ? `${item.sample_rate}Hz` : '',
    item.channels ? `${item.channels}ch` : '',
  ].filter(Boolean).join(' · ')
}

export function getAudioAssetPreview(item: FanxiuWwiseMp3ManifestRow | null | undefined) {
  if (!item) return ''
  const size = formatByteSize(item.wem_size)
  return [item.source_bank, item.encoding, size].filter(Boolean).join(' · ')
}

function getAudioIndependentPlayerUrl(item: FanxiuWwiseMp3ManifestRow | null | undefined) {
  const rawUrl = item?.player_url
  if (!rawUrl || typeof window === 'undefined') return ''
  try {
    const url = new URL(rawUrl, window.location.origin)
    if (url.pathname.startsWith('/api/') && url.port === '5173') {
      url.port = '8000'
    }
    return url.href
  } catch {
    return String(rawUrl || '')
  }
}

function getAudioIndependentMediaUrl(item: FanxiuWwiseMp3ManifestRow | null | undefined) {
  const rawUrl = item?.media_url
  if (!rawUrl || typeof window === 'undefined') return ''
  try {
    const url = new URL(rawUrl, window.location.origin)
    if (url.pathname.startsWith('/api/') && url.port === '5173') {
      url.port = '8000'
    }
    return url.href
  } catch {
    return String(rawUrl || '')
  }
}

function escapeStandalonePlayerText(value: unknown) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[char] || char))
}

function buildStandaloneAudioPlayerHtml(item: FanxiuWwiseMp3ManifestRow, mediaUrl: string) {
  const title = getAudioAssetTitle(item)
  const subtitle = getAudioAssetMeta(item)
  const path = item.relative_mp3_path || item.source_bank || ''
  return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${escapeStandalonePlayerText(title)}</title>
  <style>
    :root { color-scheme: dark; --fg: #f6f7fb; --muted: #9aa4b2; --line: #2a3240; --accent: #27c2d4; }
    * { box-sizing: border-box; }
    body {
      min-height: 100vh; margin: 0; display: grid; place-items: center; padding: 36px;
      color: var(--fg); font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #050608;
    }
    main { width: min(1040px, 92vw); display: grid; gap: 16px; }
    h1 { margin: 0; overflow-wrap: anywhere; font-size: clamp(22px, 4vw, 42px); line-height: 1.15; letter-spacing: 0; }
    .meta, .path { overflow-wrap: anywhere; color: var(--muted); font-size: 14px; line-height: 1.5; }
    .player {
      display: grid; grid-template-columns: auto 1fr auto; gap: 18px; align-items: center;
      padding: 24px 28px; background: #111722; border: 1px solid var(--line); border-radius: 8px;
      box-shadow: 0 18px 50px rgba(0, 0, 0, 0.34);
    }
    button {
      width: 72px; height: 72px; border: 0; border-radius: 50%; color: #06262c;
      font-size: 18px; font-weight: 800; background: var(--accent); cursor: pointer;
    }
    .timeline { min-width: 0; display: grid; gap: 12px; }
    .time-row { display: flex; justify-content: space-between; gap: 12px; color: var(--muted); font-variant-numeric: tabular-nums; font-size: 18px; }
    input[type="range"] { width: 100%; height: 34px; margin: 0; accent-color: var(--accent); cursor: pointer; }
    .volume { width: 128px; display: grid; gap: 8px; color: var(--muted); font-size: 13px; }
    .volume input[type="range"] { height: 24px; }
    @media (max-width: 720px) { body { padding: 18px; } .player { grid-template-columns: 1fr; } button { width: 64px; height: 64px; } .volume { width: 100%; } }
  </style>
</head>
<body>
  <main>
    <h1>${escapeStandalonePlayerText(title)}</h1>
    <div class="meta">${escapeStandalonePlayerText(subtitle)}</div>
    <div class="path">${escapeStandalonePlayerText(path)}</div>
    <section class="player">
      <button id="toggle" type="button">播放</button>
      <div class="timeline">
        <div class="time-row"><span id="current">0:00</span><span id="duration">0:00</span></div>
        <input id="progress" type="range" min="0" max="1000" value="0" step="1" aria-label="播放进度">
      </div>
      <label class="volume">音量<input id="volume" type="range" min="0" max="1" value="1" step="0.01" aria-label="音量"></label>
      <audio id="audio" preload="metadata" src="${escapeStandalonePlayerText(mediaUrl)}"></audio>
    </section>
  </main>
  <script>
    const audio = document.getElementById('audio');
    const toggle = document.getElementById('toggle');
    const progress = document.getElementById('progress');
    const current = document.getElementById('current');
    const duration = document.getElementById('duration');
    const volume = document.getElementById('volume');
    function fmt(value) {
      if (!Number.isFinite(value) || value < 0) return '0:00';
      const minutes = Math.floor(value / 60);
      const seconds = Math.floor(value % 60);
      return minutes + ':' + String(seconds).padStart(2, '0');
    }
    function sync() {
      current.textContent = fmt(audio.currentTime);
      duration.textContent = fmt(audio.duration);
      progress.value = Number.isFinite(audio.duration) && audio.duration > 0 ? String(Math.round(audio.currentTime / audio.duration * 1000)) : '0';
      toggle.textContent = audio.paused ? '播放' : '暂停';
    }
    toggle.addEventListener('click', () => { if (audio.paused) audio.play(); else audio.pause(); });
    progress.addEventListener('input', () => { if (Number.isFinite(audio.duration) && audio.duration > 0) audio.currentTime = Number(progress.value) / 1000 * audio.duration; });
    volume.addEventListener('input', () => { audio.volume = Number(volume.value); });
    window.addEventListener('keydown', event => { if (event.code !== 'Space') return; event.preventDefault(); toggle.click(); });
    audio.addEventListener('loadedmetadata', sync);
    audio.addEventListener('timeupdate', sync);
    audio.addEventListener('play', sync);
    audio.addEventListener('pause', sync);
    audio.addEventListener('ended', sync);
    sync();
  <\/script>
</body>
</html>`
}

export function openAudioIndependentPlayer(item: FanxiuWwiseMp3ManifestRow | null | undefined) {
  if (!item || typeof window === 'undefined') return
  const playerHref = getAudioIndependentPlayerUrl(item)
  if (playerHref) {
    window.open(playerHref, '_blank', 'noopener')
    return
  }
  const mediaUrl = getAudioIndependentMediaUrl(item)
  if (!mediaUrl) return
  const html = buildStandaloneAudioPlayerHtml(item, mediaUrl)
  const blobUrl = URL.createObjectURL(new Blob([html], { type: 'text/html' }))
  window.open(blobUrl, '_blank', 'noopener')
  window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60000)
}
