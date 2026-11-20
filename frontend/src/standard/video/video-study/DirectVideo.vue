<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import playerScript from 'dplayer/dist/DPlayer.min.js?url'
import dashScript from '../../../../node_modules/dashjs/dist/modern/umd/dash.all.min.js?url'
import api from '@/api'
import { createVideoPlayerPreferences } from './videoPlayerPreferences'
const props = defineProps<{ src: string; videoId: string; ownerId: string; captions?: boolean; manifest?: string }>()
const emit = defineEmits<{ ready: [HTMLVideoElement]; time: []; error: []; 'update:captions': [boolean] }>()
const preferences = createVideoPlayerPreferences(props.ownerId)
const frame = ref<HTMLIFrameElement>()
let player: any
let dash: any
let manifestUrl = ''
let alive = true
// 本地打包的成熟播放器在隔离文档中运行：仅媒体请求使用 no-referrer，不更改工作台导航策略。
const documentHtml = '<!doctype html><meta name="referrer" content="no-referrer"><style>html,body,#player{margin:0;width:100%;height:100%;background:#101418}.dplayer-video-wrap,.dplayer-video{width:100%!important;height:100%!important}.dplayer-video{object-fit:contain!important}.dplayer-icons-right{display:flex!important;align-items:center;height:38px}.dplayer-icons-right .dplayer-icon{flex:none;align-self:center}.dplayer-danloading{display:none!important}.dplayer-comment-box,.dplayer-comment-icon{display:none!important}.dplayer{--theme-color:#00aeec}</style><div id="player"></div>'
function loadFrame() {
 const doc = frame.value?.contentDocument
 if (!doc) return
 // Scope only this isolated player's Web Storage; never replace the host page's storage.
 Object.defineProperty(frame.value!.contentWindow!, 'localStorage', { configurable: true, value: preferences.sdkStorage })
 const script = doc.createElement('script')
 script.src = new URL(playerScript, location.href).href
 script.onerror = () => emit('error')
 script.onload = async () => {
  if (props.manifest) {
   const engine = doc.createElement('script')
   engine.src = new URL(dashScript, location.href).href
   try { await new Promise<void>((resolve, reject) => { engine.onload = () => resolve(); engine.onerror = reject; doc.head.append(engine) }) }
   catch { emit('error'); return }
  }
  if (!alive || !frame.value?.contentWindow) return
  const DPlayer = (frame.value.contentWindow as any).DPlayer
  player = new DPlayer({ container: doc.querySelector('#player'), lang: 'zh-cn', theme: '#00aeec',
   loop: preferences.read().loop,
   video: { url: props.src, type: props.manifest ? 'biliDash' : 'normal', customType: {
    biliDash: (video: HTMLVideoElement) => {
     const win = frame.value!.contentWindow as any
     manifestUrl = win.URL.createObjectURL(new win.Blob([props.manifest], { type: 'application/dash+xml' }))
     dash = win.dashjs.MediaPlayer().create()
     dash.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false, audio: false } } } })
     dash.initialize(video, manifestUrl, false)
    },
   } }, autoplay: false, preload: 'metadata', hotkey: true,
   playbackSpeed: [0.5,0.75,1,1.25,1.5,2],
   danmaku: props.videoId.startsWith('local-') ? undefined : { id: props.videoId, api: '/unused', bottom: '18%' },
   apiBackend: {
    read: async (options: any) => {
     try { const { data } = await api.get(`/video-study/${props.videoId}/danmaku`, { timeout: 60000 }); if (alive) options.success(data.items.map((d: any) => ({ ...d, type: ['right','top','bottom'][d.type], color: '#' + Number(d.color).toString(16).padStart(6, '0') }))) }
     catch { if (alive) options.success([]) }
    },
    send: (options: any) => options.error('请到 B 站发送弹幕'),
   },
   contextmenu: props.videoId.startsWith('local-') ? [] : [{ text: '在 B 站打开原视频', link: `https://www.bilibili.com/video/${props.videoId}/` }],
  })
  const media: HTMLVideoElement = player.video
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
  // 使用播放器同一设置面板；不再在画面外堆放字幕控件。
  const captionRow = doc.createElement('div')
  captionRow.className = 'dplayer-setting-item codeyun-caption-setting'
  captionRow.setAttribute('role', 'switch')
  captionRow.tabIndex = 0
  captionRow.innerHTML = '<span class="dplayer-label">叠加字幕</span><div class="dplayer-toggle"><input type="checkbox" tabindex="-1"><label></label></div>'
  const update = () => {
   const enabled = !props.captions
   emit('update:captions', enabled)
  }
  captionRow.onclick = e => { e.preventDefault(); update() }
  captionRow.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); update() } }
  doc.querySelector('.dplayer-setting-origin-panel')?.append(captionRow)
  syncCaptionSetting()
  player.on('timeupdate', () => emit('time'))
  player.on('seeked', () => emit('time'))
  player.on('error', () => emit('error'))
  emit('ready', player.video)
 }
 doc.head.append(script)
}
function syncCaptionSetting() {
 const row = frame.value?.contentDocument?.querySelector('.codeyun-caption-setting')
 row?.setAttribute('aria-checked', String(Boolean(props.captions)))
 const input = row?.querySelector('input')
 if (input) input.checked = Boolean(props.captions)
}
watch(() => props.captions, syncCaptionSetting)
watch(() => props.src, src => { if (player) player.switchVideo({ url: src, type: 'normal' }) })
onBeforeUnmount(() => { alive = false; dash?.reset(); player?.destroy(); if (manifestUrl) (frame.value?.contentWindow as any)?.URL.revokeObjectURL(manifestUrl) })
</script>
<template><iframe ref="frame" title="视频播放器" :srcdoc="documentHtml" allow="autoplay; fullscreen; picture-in-picture" allowfullscreen @load="loadFrame" /></template>
<style scoped>iframe{width:100%;aspect-ratio:16/9;max-height:65vh;display:block;border:0;border-radius:8px;background:#101418}</style>
