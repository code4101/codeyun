import React, { useEffect, useRef } from 'react'
import playerScript from 'dplayer/dist/DPlayer.min.js?url'
import dashScript from '../../../../node_modules/dashjs/dist/modern/umd/dash.all.min.js?url'
import api from '@/api'
import { createVideoPlayerPreferences } from './videoPlayerPreferences'
import { studyEndpoint } from './studyVideoTypes'

interface PlayerProps {
  src: string
  videoId: string
  ownerId: string
  captions: boolean
  manifest?: string
  onReady: (media: HTMLVideoElement) => void
  onTime: () => void
  onError: () => void
  onCaptions: (enabled: boolean) => void
}

interface Player {
  video: HTMLVideoElement
  speed: (value: number) => void
  on: (event: string, listener: () => void) => void
  destroy: () => void
}

interface DashPlayer {
  on: (event: string, listener: () => void) => void
  updateSettings: (settings: object) => void
  initialize: (video: HTMLVideoElement, url: string, autoplay: boolean) => void
  reset: () => void
}

type PlayerWindow = Window & typeof globalThis & {
  DPlayer: new (options: object) => Player
  dashjs: { MediaPlayer: () => { create: () => DashPlayer } }
}

// Requests originating in the embedded player omit the referrer. The site keeps its own policy.
const playerDocument = `<!doctype html><meta name="referrer" content="no-referrer">
  <style>
    html,body,#player { margin:0; width:100%; height:100%; background:#101418 }
    .dplayer-video-wrap,.dplayer-video { width:100%!important; height:100%!important }
    .dplayer-video { object-fit:contain!important }
    .dplayer-icons-right { display:flex!important; align-items:center; height:38px }
    .dplayer-icons-right .dplayer-icon { flex:none; align-self:center }
    .dplayer-danloading,.dplayer-comment-box,.dplayer-comment-icon { display:none!important }
    .dplayer { --theme-color:#00aeec }
  </style><div id="player"></div>`

function loadScript(doc: Document, src: string) {
  return new Promise<void>((resolve, reject) => {
    const script = doc.createElement('script')
    script.src = new URL(src, location.href).href
    script.onload = () => resolve()
    script.onerror = reject
    doc.head.append(script)
  })
}

function syncCaptionSetting(doc: Document | null | undefined, enabled: boolean) {
  const row = doc?.querySelector('.codeyun-caption-setting')
  row?.setAttribute('aria-checked', String(enabled))
  const input = row?.querySelector('input')
  if (input) input.checked = enabled
}

export function DirectVideo(props: PlayerProps) {
  const frame = useRef<HTMLIFrameElement>(null)
  const cleanup = useRef<() => void>(undefined)
  const latest = useRef(props)
  latest.current = props

  useEffect(() => () => cleanup.current?.(), [])
  useEffect(() => { syncCaptionSetting(frame.current?.contentDocument, props.captions) }, [props.captions])

  function loadFrame() {
    cleanup.current?.()
    const doc = frame.current?.contentDocument
    const win = frame.current?.contentWindow as PlayerWindow | null | undefined
    if (!doc || !win) return
    const { src, videoId, ownerId, manifest } = latest.current
    const preferences = createVideoPlayerPreferences(ownerId)
    const controller = new AbortController()
    const { signal } = controller
    let player: Player | undefined
    let dash: DashPlayer | undefined
    let manifestUrl = ''
    cleanup.current = () => {
      controller.abort()
      dash?.reset()
      player?.destroy()
      if (manifestUrl) win.URL.revokeObjectURL(manifestUrl)
    }

    Object.defineProperty(win, 'localStorage', { configurable: true, value: preferences.sdkStorage })
    async function install() {
      if (!doc || !win) return
      await loadScript(doc, playerScript)
      if (signal.aborted) return
      if (manifest) await loadScript(doc, dashScript)
      if (signal.aborted) return
      player = new win.DPlayer({
        container: doc.querySelector('#player'), lang: 'zh-cn', theme: '#00aeec', loop: preferences.read().loop,
        video: { url: src, type: manifest ? 'biliDash' : 'normal', customType: {
          biliDash(media: HTMLVideoElement) {
            // Relay paths are host-relative so the same manifest works in development and behind the public gateway.
            const source = (manifest ?? '').split('<BaseURL>/api/').join(`<BaseURL>${location.origin}/api/`)
            manifestUrl = win.URL.createObjectURL(new win.Blob([source], { type: 'application/dash+xml' }))
            dash = win.dashjs.MediaPlayer().create()
            dash.on('error', () => { if (!signal.aborted) latest.current.onError() })
            dash.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false, audio: false } } } })
            dash.initialize(media, manifestUrl, false)
          },
        } },
        autoplay: false, preload: 'metadata', hotkey: true,
        playbackSpeed: [0.5, 0.75, 1, 1.25, 1.5, 2],
        danmaku: videoId.startsWith('BV') ? { id: videoId, api: '/unused', bottom: '18%' } : undefined,
        apiBackend: {
          async read(options: { success: (items: unknown[]) => void }) {
            try {
              const { data } = await api.get<{ items: { type: number; color: number }[] }>(`${studyEndpoint(videoId)}/danmaku`, { timeout: 60_000, signal })
              if (!signal.aborted) options.success(data.items.map(item => ({
                ...item, type: ['right', 'top', 'bottom'][item.type], color: `#${Number(item.color).toString(16).padStart(6, '0')}`,
              })))
            } catch { if (!signal.aborted) options.success([]) }
          },
          send(options: { error: (message: string) => void }) { options.error('请到 B 站发送弹幕') },
        },
        contextmenu: videoId.startsWith('BV') ? [{ text: '在 B 站打开原视频', link: `https://www.bilibili.com/video/${videoId}/` }] : [],
      })
      attachPlayer(doc, player, preferences)
      player.on('timeupdate', () => { if (!signal.aborted) latest.current.onTime() })
      player.on('seeked', () => { if (!signal.aborted) latest.current.onTime() })
      player.on('error', () => { if (!signal.aborted) latest.current.onError() })
      latest.current.onReady(player.video)
    }
    void install().catch(() => { if (!signal.aborted) latest.current.onError() })
  }

  function attachPlayer(doc: Document, player: Player, preferences: ReturnType<typeof createVideoPlayerPreferences>) {
    const media = player.video
    const saved = preferences.read()
    media.defaultPlaybackRate = saved.playbackRate
    player.speed(saved.playbackRate)
    media.muted = saved.muted
    player.on('ratechange', () => {
      if (media.defaultPlaybackRate !== media.playbackRate) media.defaultPlaybackRate = media.playbackRate
      preferences.update({ playbackRate: media.playbackRate })
    })
    player.on('volumechange', () => {
      preferences.update({ muted: media.muted })
      preferences.sdkStorage.setItem('dplayer-volume', String(media.volume))
    })
    doc.querySelector('.dplayer-setting-loop')?.addEventListener('click', () => {
      preferences.update({ loop: Boolean(doc.querySelector<HTMLInputElement>('.dplayer-setting-loop input')?.checked) })
    })
    const row = doc.createElement('div')
    row.className = 'dplayer-setting-item codeyun-caption-setting'
    row.setAttribute('role', 'switch')
    row.tabIndex = 0
    row.innerHTML = '<span class="dplayer-label">叠加字幕</span><div class="dplayer-toggle"><input type="checkbox" tabindex="-1"><label></label></div>'
    const toggleCaptions = () => latest.current.onCaptions(!latest.current.captions)
    row.onclick = event => { event.preventDefault(); toggleCaptions() }
    row.onkeydown = event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); toggleCaptions() }
    }
    doc.querySelector('.dplayer-setting-origin-panel')?.append(row)
    syncCaptionSetting(doc, latest.current.captions)
  }

  return <iframe className="study-player-frame" ref={frame} title="视频播放器" srcDoc={playerDocument}
    allow="autoplay; fullscreen; picture-in-picture" allowFullScreen onLoad={loadFrame} />
}
