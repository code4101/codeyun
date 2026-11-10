<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import api from '@/api'
import DirectVideo from './DirectVideo.vue'

type Segment = { start: number; end: number; text: string }
type Study = { title: string; duration: number; media_url: string; source_url: string; subtitle_source: string; segments: Segment[] }
const route = useRoute()
const id = computed(() => String(route.query.id || 'BV17C4P6CE5f'))
const study = ref<Study>()
const video = ref<HTMLVideoElement>()
const rows = ref<HTMLElement>()
const current = ref(0)
const follow = ref(true)
const query = ref('')
const error = ref('')
const rate = ref(1)
const source = ref<'online' | 'local'>('online')
const onlineUrl = ref('')
const connecting = ref(false)
let generation = 0
async function connectOnline(refresh = false) {
  const request = ++generation
  connecting.value = true; onlineUrl.value = ''; video.value = undefined; error.value = ''
  try {
    const result = await api.get(`/video-study/${encodeURIComponent(id.value)}/online`, { params: { refresh }, timeout: 60000 })
    if (request === generation) onlineUrl.value = result.data.url
  } catch (e: any) {
    if (request === generation) error.value = e.response?.data?.detail || '连接 B 站失败，请重试或切换本地视频'
  } finally { if (request === generation) connecting.value = false }
}
function setOnlineMedia(element: HTMLVideoElement) {
  video.value = element
  element.playbackRate = rate.value
  current.value = 0
}
watch(source, () => {
  ++generation; current.value = 0; error.value = ''; video.value = undefined
  if (source.value === 'online') void connectOnline()
})
const active = computed(() => {
  const segments = study.value?.segments || []
  let lo = 0, hi = segments.length - 1, found = -1
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1
    if (segments[mid]!.start <= current.value) { found = mid; lo = mid + 1 } else hi = mid - 1
  }
  return found >= 0 && current.value < segments[found]!.end ? found : -1
})
const visible = computed(() => (study.value?.segments || []).map((s, index) => ({ ...s, index }))
  .filter(s => s.text.toLowerCase().includes(query.value.trim().toLowerCase())))
function stamp(t: number) { return `${Math.floor(t / 60).toString().padStart(2, '0')}:${Math.floor(t % 60).toString().padStart(2, '0')}` }
function seek(t: number) {
  if (!video.value) return
  follow.value = true
  video.value.currentTime = t
  current.value = t
  void video.value.play().catch(() => { error.value = '请点击播放器开始播放' })
}
function sync() { current.value = video.value?.currentTime || 0 }
async function scrollActive() {
  await nextTick()
  const container = rows.value
  const row = container?.querySelector<HTMLElement>(`[data-index="${active.value}"]`)
  if (row && container) container.scrollTo({ top: row.offsetTop - container.clientHeight / 2 + row.clientHeight / 2, behavior: 'smooth' })
}
watch(active, () => { if (follow.value && !query.value) void scrollActive() })
watch(query, async () => {
  await nextTick()
  if (!query.value && follow.value) void scrollActive()
  else if (rows.value) rows.value.scrollTop = 0
})
watch(rate, () => { if (video.value) video.value.playbackRate = rate.value })
async function load() {
  error.value = ''; study.value = undefined; current.value = 0
  try {
    study.value = (await api.get(`/video-study/${encodeURIComponent(id.value)}`)).data
    if (source.value === 'online') await connectOnline()
  }
  catch (e: any) { error.value = e.response?.data?.detail || '加载失败，请稍后刷新' }
}
watch(id, load)
onMounted(load)
let captionUrl = ''
async function exportCaptions() {
  const result = await api.get(`/video-study/${id.value}/subtitles.vtt`, { responseType: 'blob' })
  if (captionUrl) URL.revokeObjectURL(captionUrl)
  captionUrl = URL.createObjectURL(result.data)
  const a = document.createElement('a'); a.href = captionUrl; a.download = `${id.value}.vtt`; a.click()
}
onBeforeUnmount(() => { ++generation; if (captionUrl) URL.revokeObjectURL(captionUrl) })
</script>

<template>
  <main class="study">
    <header><div><span class="eyebrow">视频研读</span><h1>{{ study?.title || (error ? '视频加载失败' : '正在加载视频…') }}</h1></div>
      <a v-if="study" :href="study.source_url" target="_blank" rel="noreferrer">B 站原视频 ↗</a></header>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div v-if="study" class="panes">
      <section class="player-pane">
        <div class="source-picker"><label>视频来源 <select v-model="source"><option value="online">B 站直连 · 720p</option><option value="local">本地视频 · 1080p</option></select></label>
          <button v-if="source === 'online'" :disabled="connecting" @click="connectOnline(true)">重新连接</button></div>
        <p v-if="source === 'online' && connecting" class="hint">正在连接 B 站视频…</p>
        <DirectVideo v-if="source === 'online' && onlineUrl" :src="onlineUrl" @ready="setOnlineMedia" @time="sync" @error="error = 'B 站视频加载失败，请重新连接或切换本地视频'" />
        <video v-if="source === 'local'" ref="video" :src="study.media_url" controls preload="metadata" playsinline
          @timeupdate="sync" @seeked="sync" @loadedmetadata="video && (video.playbackRate = rate)"
          @error="error = '视频加载失败，刷新页面可重新获取播放授权'" />
        <div class="transport"><span>{{ stamp(current) }} / {{ stamp(study.duration) }}</span>
          <label>播放速度 <select v-model="rate"><option v-for="speed in [0.75, 1, 1.25, 1.5, 2]" :key="speed" :value="speed">{{ speed }}×</option></select></label></div>
        <div class="now"><span>正在播放</span><p>{{ active >= 0 ? study.segments[active]?.text : '当前为无字幕片段' }}</p></div>
        <p class="hint">点击右侧字幕跳转；拖动视频进度条，字幕会同步定位。<br>字幕来自 B 站 AI 中文轨道，可能含识别错误。</p>
      </section>
      <section class="transcript-pane">
        <div class="transcript-header"><strong>字幕文稿 <small>{{ study.segments.length }} 段</small></strong><button @click="exportCaptions">导出 VTT</button></div>
        <input v-model="query" type="search" placeholder="搜索字幕内容…" aria-label="搜索字幕" />
        <div class="follow"><span>{{ query ? `找到 ${visible.length} 段` : '点击任意一行开始播放' }}</span>
          <button :class="{ selected: follow }" @click="query = ''; follow = true; scrollActive()">{{ follow ? '跟随播放中' : '回到当前播放位置' }}</button></div>
        <div ref="rows" class="rows" @wheel.passive="follow = false" @touchmove.passive="follow = false" @pointerdown="follow = false">
          <button v-for="segment in visible" :key="segment.index" :data-index="segment.index"
            class="subtitle-row" :class="{ active: active === segment.index }" :aria-current="active === segment.index ? 'true' : undefined"
            @click="seek(segment.start)"><time>{{ stamp(segment.start) }}</time><span>{{ segment.text }}</span></button>
          <p v-if="!visible.length" class="hint">没有匹配的字幕</p>
        </div>
      </section>
    </div>
  </main>
</template>

<style scoped>
.source-picker{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;font-size:13px;color:#5d6978}
.study{height:100%;min-height:0;overflow:auto;background:#f6f7fa;color:#202b3b;padding:24px 30px;box-sizing:border-box;font-family:inherit}header{display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:22px}.eyebrow{font-size:12px;letter-spacing:2px;color:#537d77}h1{font-size:23px;line-height:1.4;margin:6px 0 0;font-weight:650}a{color:#46746e;font-size:13px;white-space:nowrap}.panes{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(330px,1fr);gap:24px;height:calc(100% - 95px);min-height:500px}.player-pane{min-width:0}video{width:100%;max-height:65vh;background:#101418;display:block;border-radius:12px}.transport{display:flex;justify-content:space-between;align-items:center;margin:14px 0;font-size:13px;color:#5d6978}select{padding:5px;border:1px solid #d4dce1;border-radius:5px}.now{padding:20px 22px;background:#e9f1ef;border-radius:12px;margin-top:24px}.now>span{font-size:12px;color:#537d77}.now p{font-size:19px;line-height:1.7;margin:8px 0 0;min-height:32px}.hint{font-size:13px;color:#78818d;line-height:1.9}.transcript-pane{display:flex;flex-direction:column;min-height:0;background:white;border:1px solid #e3e7eb;border-radius:12px;overflow:hidden}.transcript-header{display:flex;justify-content:space-between;align-items:center;padding:18px 20px 12px}small{font-size:12px;font-weight:400;color:#86909c;margin-left:8px}button{font-family:inherit;cursor:pointer}button:not(.subtitle-row){border:0;background:transparent;color:#46746e;font-size:12px;padding:5px 0}input{margin:0 20px;padding:10px 12px;border:1px solid #dfe4e8;border-radius:7px;outline-color:#5a8a80}.follow{padding:12px 20px;display:flex;align-items:center;justify-content:space-between;font-size:12px;color:#8a929b}.rows{position:relative;flex:1;overflow:auto;min-height:200px;padding:0 8px 20px;scrollbar-width:thin}.subtitle-row{display:flex;width:100%;align-items:baseline;gap:16px;text-align:left;border:0;border-left:3px solid transparent;border-radius:6px;background:transparent;padding:11px 12px;color:#45505d;font-size:14px;line-height:1.7}.subtitle-row time{flex-shrink:0;color:#949eaa;font-size:12px;font-variant-numeric:tabular-nums}.subtitle-row:hover{background:#f4f7f6}.subtitle-row.active{background:#e8f2ee;border-left-color:#4a8274;color:#1e5c4b}.subtitle-row.active time{color:#4a8274}.error{color:#b23d3d}@media(max-width:850px){.study{padding:16px}.panes{display:flex;flex-direction:column;height:auto;min-height:0}.transcript-pane{height:60vh;min-height:350px}h1{font-size:18px}header{align-items:flex-start}.now{margin-top:14px}}
</style>
