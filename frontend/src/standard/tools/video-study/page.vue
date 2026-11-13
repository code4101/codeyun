<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api from '@/api'
import DirectVideo from './DirectVideo.vue'
import { setVideoCaptions } from './videoCaptions'
import { createVideoPlayerPreferences } from './videoPlayerPreferences'
import TranscriptTool from './TranscriptTool.vue'
import { activeSeekFragment } from './seekFragments'
import CommentsTool from './CommentsTool.vue'
import { useVideoKeyframes } from './useVideoKeyframes'
import VideoResourcesTool from './VideoResourcesTool.vue'
import DockWorkspace from '@/components/docking/DockWorkspace.vue'
import { useDockLayout } from '@/components/docking/useDockLayout'
import WorkspaceMenu from '@/components/editor-workspace/WorkspaceMenu.vue'
import { dockWindowMenuItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { useUserStore } from '@/store/userStore'
import { jwtDecode } from 'jwt-decode'
import '@/standard/pdf/library/readerTheme.css'
const user = useUserStore()
// 刷新时 profile 尚未到达；正常会话的 sub 已含账号 ID，避免读到另一套默认布局。
function layoutOwner() {
 try { return jwtDecode(user.token || '').sub || user.user?.id || 'owner' }
 catch { return user.user?.id || 'owner' }
}
const preferences = createVideoPlayerPreferences(String(layoutOwner()))
const layoutKey = `codeyun.video-study.dock:${layoutOwner()}`
const dock = useDockLayout(layoutKey, [
 { id: 'resources', title: 'B 站', icon: 'bilibili', position: 'left', open: true },
 { id: 'chan-resources', title: '禅课', icon: 'lotus', position: 'left', open: true },
 { id: 'subtitles', title: '字幕', icon: 'subtitles', position: 'right', open: true },
 { id: 'comments', title: '评论', icon: 'chat', position: 'bottom' },
])
if (!localStorage.getItem(layoutKey)) dock.resize('right', 420)
const menus = computed<WorkspaceMenuItem[]>(() => [
 { id: 'file', label: '文件', children: [...(isLocal.value ? [] : [{ id: 'original', label: '在 B 站打开原视频' }]), { id: 'export', label: '导出字幕 VTT' }] },
 { id: 'playback', label: '播放', children: [{ id: 'play', label: '播放 / 暂停' }, ...(isLocal.value ? [] : [{ id: 'online', label: 'B 站直连' }, ...(study.value?.media_url ? [{ id: 'local', label: '本地视频' }] : []), { id: 'reconnect', label: '重新连接 B 站' }])] },
 { id: 'tools', label: '工具', children: dock.tools.filter(t => !isLocal.value || t.id !== 'comments').map(t => ({ id: `tool:${t.id}`, label: `${dock.visible(t.id) ? '✓ ' : ''}${t.title}` })) },
 { id: 'window', label: '窗口', children: dockWindowMenuItems(dock) },
])
function menuCommand(command: string) {
 if (executeDockWindowCommand(dock, command)) return
 if (command.startsWith('tool:')) { dock.open(command.slice(5)); return }
 if (command === 'original') window.open(study.value?.source_url, '_blank', 'noopener,noreferrer')
 if (command === 'export') void exportCaptions()
 if (command === 'online' || command === 'local') { source.value = command === 'local' && !study.value?.media_url ? 'online' : command; void changeSource() }
 if (command === 'reconnect') void connectOnline(true)
 if (command === 'play' && video.value) { if (video.value.paused) void video.value.play(); else video.value.pause() }
}

type Segment = { start: number; end: number; text: string }
type Study = { title: string; duration: number; media_url: string; source_url: string; subtitle_source: string; subtitle_status: string; segments: Segment[] }
const route = useRoute()
const router = useRouter()
function openResource(videoId: string) { void router.push({ query: { ...route.query, id: videoId } }) }
const id = computed(() => String(route.query.id || 'BV17C4P6CE5f'))
const isLocal = computed(() => id.value.startsWith('local-'))
const study = ref<Study>()
const video = ref<HTMLVideoElement>()
const frames = useVideoKeyframes(id, video)
const captionSettingKey = () => `codeyun.video-study.captions:${layoutOwner()}:${id.value}`
const overlayCaptions = ref(localStorage.getItem(captionSettingKey()) === 'on')
watch(id, () => { overlayCaptions.value = localStorage.getItem(captionSettingKey()) === 'on' })
watch(overlayCaptions, enabled => localStorage.setItem(captionSettingKey(), enabled ? 'on' : 'off'))
watch([video, () => study.value?.segments, overlayCaptions], ([media, segments, enabled]) => {
 if (media && segments) setVideoCaptions(media, segments, enabled)
})
const current = ref(0)
const error = ref('')
const source = ref<'online' | 'local'>(preferences.read().source)
const onlineUrl = ref('')
const manifest = ref(''), quality = ref(preferences.read().quality), qualities = ref<{id:number;label:string}[]>([])
let resume = { time: 0, playing: false }
async function changeQuality() { preferences.update({ quality: quality.value }); resume = { time: video.value?.currentTime || current.value, playing: Boolean(video.value && !video.value.paused) }; await connectOnline() }
const connecting = ref(false)
let generation = 0
async function connectOnline(refresh = false) {
  if (isLocal.value) return
  const request = ++generation
  connecting.value = true; onlineUrl.value = ''; video.value = undefined; error.value = ''
  try {
    const result = await api.get(`/video-study/${encodeURIComponent(id.value)}/online`, { params: { refresh, quality: preferences.read().quality }, timeout: 60000 })
    if (request === generation) { manifest.value = result.data.manifest || ''; onlineUrl.value = result.data.url || 'dash'; quality.value = result.data.quality; qualities.value = result.data.qualities || [] }
  } catch (e: any) {
    if (request === generation) error.value = e.response?.data?.detail || '连接 B 站失败，请重试或切换本地视频'
  } finally { if (request === generation) connecting.value = false }
}
function setOnlineMedia(element: HTMLVideoElement) {
  video.value = element
  const saved = resume
  resume = { time: 0, playing: false }
  current.value = saved.time
  const restore = () => {
    element.currentTime = saved.time
    if (saved.playing) void element.play().catch(() => {})
  }
  if (element.readyState >= 1) restore()
  else element.addEventListener('loadedmetadata', restore, { once: true })
}
async function changeSource() {
  preferences.update({ source: source.value })
  ++generation; current.value = 0; error.value = ''; video.value = undefined
  if (source.value === 'online') await connectOnline()
}
const active = computed(() => {
  const segments = study.value?.segments || []
  let lo = 0, hi = segments.length - 1, found = -1
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1
    if (segments[mid]!.start <= current.value) { found = mid; lo = mid + 1 } else hi = mid - 1
  }
  return found >= 0 && current.value < segments[found]!.end ? found : -1
})
const currentFragment = computed(() => activeSeekFragment(study.value?.segments[active.value], current.value))
function stamp(t: number) { return `${Math.floor(t / 60).toString().padStart(2, '0')}:${Math.floor(t % 60).toString().padStart(2, '0')}` }
function seek(t: number) {
  if (!video.value) return
  video.value.currentTime = t
  current.value = t
  void video.value.play().catch(() => { error.value = '请点击播放器开始播放' })
}
function sync() { current.value = video.value?.currentTime || 0 }
async function load() {
  const request = ++studyGeneration
  ++generation; video.value = undefined; onlineUrl.value = ''; connecting.value = false
  resume = { time: 0, playing: false }
  error.value = ''; study.value = undefined; current.value = 0
  source.value = isLocal.value ? 'local' : 'online'
  if (isLocal.value) dock.close('comments')
  try {
    const result = await api.get(`/video-study/${encodeURIComponent(id.value)}`)
    if (request !== studyGeneration) return
    study.value = result.data
    source.value = isLocal.value || (preferences.read().source === 'local' && study.value?.media_url) ? 'local' : 'online'
    quality.value = preferences.read().quality
    if (source.value === 'online') await connectOnline()
  }
  catch (e: any) { if (request === studyGeneration) error.value = e.response?.data?.detail || '加载失败，请稍后刷新' }
}
let studyGeneration = 0
watch(id, load)
onMounted(load)
// Refresh optional assets without reconnecting the player or changing its position.
let assetsTimer: ReturnType<typeof setTimeout> | undefined
let disposed = false
async function refreshAssets() {
  if (disposed) return
  const videoId = id.value
  if (study.value && study.value.subtitle_status !== 'ready') {
    try {
      const { data } = await api.get(`/video-study/${encodeURIComponent(videoId)}`)
      if (!disposed && id.value === videoId && study.value) {
        study.value = { ...study.value, segments: data.segments, subtitle_source: data.subtitle_source,
          subtitle_status: data.subtitle_status, media_url: data.media_url }
      }
    } catch { /* A temporary connection failure must not interrupt playback. */ }
  }
  if (!disposed) assetsTimer = setTimeout(() => void refreshAssets(), 10000)
}
onMounted(() => { assetsTimer = setTimeout(() => void refreshAssets(), 10000) })
let captionUrl = ''
async function exportCaptions() {
  const result = await api.get(`/video-study/${id.value}/subtitles.vtt`, { responseType: 'blob' })
  if (captionUrl) URL.revokeObjectURL(captionUrl)
  captionUrl = URL.createObjectURL(result.data)
  const a = document.createElement('a'); a.href = captionUrl; a.download = `${id.value}.vtt`; a.click()
}
onBeforeUnmount(() => { disposed = true; clearTimeout(assetsTimer); ++generation; ++studyGeneration; if (captionUrl) URL.revokeObjectURL(captionUrl) })
</script>
<template>
 <main class="study-workspace library-reader-theme-dialog is-reader-theme-standard">
  <WorkspaceMenu :items="menus" @select="menuCommand" />
  <p v-if="error" class="error" role="alert">{{ error }}</p>
  <DockWorkspace :dock="dock" mobile-tools>
   <template #chan-resources><VideoResourcesTool group="chan" :selected-id="id" @open="openResource" /></template>
   <template #resources><VideoResourcesTool group="bilibili" :selected-id="id" @open="openResource" /></template>
   <section v-if="study" class="player-pane">
    <h1>{{ study.title }}</h1>
    <div class="source-picker"><template v-if="!isLocal"><label>视频来源 <select v-model="source" aria-label="视频来源" @change="changeSource"><option value="online">B 站直连</option><option v-if="study.media_url" value="local">本地视频</option></select></label><label v-if="source === 'online' && qualities.length">清晰度 <select v-model="quality" aria-label="视频清晰度" :disabled="connecting" @change="changeQuality"><option v-for="q in qualities" :key="q.id" :value="q.id">{{ q.label }}</option></select></label><button v-if="source === 'online'" :disabled="connecting" @click="connectOnline(true)">重新连接</button></template><button class="save-frame" aria-label="保存图片" :disabled="frames.busy || !frames.canCapture" @click="frames.save">{{ frames.busy ? '保存中…' : frames.saved ? '已保存' : '保存图片' }}</button></div>
    <p v-if="frames.error" class="error" role="alert">{{ frames.error }}</p>
    <p v-if="isLocal" class="hint">{{ study.subtitle_source.startsWith('ocr-reviewed') ? '画面字幕逐段校对 · 结合语音时间轴' : study.subtitle_source.startsWith('ocr-corrected') ? '画面字幕自动校正 · 保留语音时间轴与原始识别稿' : '本机语音转写 · 时间按语音停顿估计，专有名词可能有误' }}</p>
    <p v-if="connecting" class="hint">正在连接 B 站视频…</p>
    <DirectVideo v-if="source === 'local' || onlineUrl" :key="id + source" :video-id="id" :owner-id="String(layoutOwner())" :manifest="source === 'online' ? manifest : undefined" v-model:captions="overlayCaptions" :src="source === 'online' ? onlineUrl : study.media_url" @ready="setOnlineMedia" @time="sync" @error="error = '视频加载失败，请重新连接或切换视频来源'" />
   </section>
   <template #subtitles="{ active: shown }"><TranscriptTool v-if="study" :key="id" editable :video-id="id" :segments="study.segments" :subtitle-status="study.subtitle_status" :current-sentence="active" :current-fragment="currentFragment" :active="shown" :frames="frames.items" @delete-frame="frames.change($event, 'delete')" @seek="seek" /></template>
   <template #comments><CommentsTool v-if="study && !isLocal" :key="id" :video-id="id" @seek="seek" /><p v-else class="hint">本地课程暂无评论</p></template>
  </DockWorkspace>
 </main>
</template>
<style scoped>
.study-workspace{height:100%;min-height:0;min-width:0;display:flex;flex-direction:column;overflow:hidden}.player-pane{padding:20px;min-width:0}h1{font-size:20px;margin:0 0 18px;color:var(--reader-text)}video{display:block;width:100%;max-height:65vh;background:#101418;border-radius:8px}.source-picker,.transport{display:flex;align-items:center;justify-content:flex-start;flex-wrap:wrap;gap:12px;font-size:12px;margin:12px 0;color:var(--reader-muted)}button{border:0;background:none;color:var(--reader-link);cursor:pointer;font:inherit}button:disabled{opacity:.5;cursor:default}select{font:inherit;color:var(--reader-text);background:var(--reader-content);border:1px solid var(--reader-border);padding:4px}.playback-options{display:flex;gap:14px;align-items:center;flex-wrap:wrap}.hint{color:var(--reader-muted);font-size:13px}.error{margin:0;padding:8px 14px;background:#fff0ec;color:#a33725;font-size:12px}
</style>
