<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import api from '@/api'
import { transcriptParagraphs, segmentSeparator, type Segment } from './transcriptParagraphs'
import { seekFragments } from './seekFragments'
import { transcriptSearch } from './transcriptSearch'
import type { Keyframe } from './useVideoKeyframes'
const props = defineProps<{ videoId: string; segments: Segment[]; subtitleStatus?: string; currentSentence: number; currentFragment: number; frames?: Keyframe[]; editable?: boolean; active?: boolean }>()
const emit = defineEmits<{ seek: [number]; deleteFrame: [Keyframe] }>()
const mine = ref<Segment[]>([]), revision = ref(0), query = ref(''), follow = ref(true)
const rows = ref<HTMLElement>(), editing = ref(-1), draft = ref(''), status = ref(''), error = ref('')
const saving = ref(false)
const loaded = ref(false)
const source = computed(() => props.editable && loaded.value ? mine.value : props.segments)
// 修改文字不改变段落归属：两份字幕共用原始时间轴上的段落边界。
const paragraphs = computed(() => transcriptParagraphs(props.segments))
// Assign by the saved timestamp, independently of later sentence/paragraph edits.
const paragraphFrames = computed(() => paragraphs.value.map((p, i) => (props.frames || []).filter(f =>
  f.time >= (i === 0 ? 0 : p.start) && f.time < (paragraphs.value[i + 1]?.start ?? Infinity))))
const visible = computed(() => paragraphs.value.map((p, i) => {
  const parts = source.value.slice(p.first, p.last + 1)
  return { ...p, i, parts, frames: paragraphFrames.value[i] || [], chunks: transcriptSearch(parts.map(s => s.text), query.value) }
}).filter(p => !query.value.trim() || p.chunks.some(chunks => chunks.some(c => c.match))))
const frameMenu = ref<{ frame: Keyframe; x: number; y: number }>()
const frameMenuRoot = ref<HTMLElement>()
const frameMenuTheme = ref<Record<string, string>>({})
let frameMenuTrigger: HTMLElement | null = null
function closeFrameMenu() { frameMenu.value = undefined }
async function openFrameMenu(event: MouseEvent, frame: Keyframe) {
  stopFollowing()
  frameMenuTrigger = (event.target as HTMLElement).closest<HTMLElement>('.frame-image')
  const style = getComputedStyle(frameMenuTrigger || event.target as HTMLElement)
  frameMenuTheme.value = Object.fromEntries(['--reader-content', '--reader-text', '--reader-border', '--reader-hover'].map(name => [name, style.getPropertyValue(name).trim()]))
  frameMenu.value = { frame, x: Math.max(4, Math.min(event.clientX, innerWidth - 140)), y: Math.max(4, Math.min(event.clientY, innerHeight - 44)) }
  await nextTick()
  const bounds = frameMenuRoot.value?.getBoundingClientRect()
  if (bounds && frameMenu.value) {
    frameMenu.value.x = Math.max(4, Math.min(frameMenu.value.x, innerWidth - bounds.width - 4))
    frameMenu.value.y = Math.max(4, Math.min(frameMenu.value.y, innerHeight - bounds.height - 4))
    frameMenuRoot.value?.querySelector<HTMLButtonElement>('button')?.focus({ preventScroll: true })
  }
}
function outsideFrameMenu(event: Event) { if (!frameMenuRoot.value?.contains(event.target as Node)) closeFrameMenu() }
function frameMenuKey(event: KeyboardEvent) {
  if (frameMenu.value && ['PageUp', 'PageDown', 'Tab'].includes(event.key)) closeFrameMenu()
  if (event.key === 'Escape' && frameMenu.value) { event.preventDefault(); closeFrameMenu(); frameMenuTrigger?.focus({ preventScroll: true }) }
}
function deleteMenuFrame() {
  const frame = frameMenu.value?.frame
  closeFrameMenu()
  if (frame) emit('deleteFrame', frame)
}
onMounted(() => {
  window.addEventListener('pointerdown', outsideFrameMenu)
  window.addEventListener('keydown', frameMenuKey)
  window.addEventListener('resize', closeFrameMenu)
  // Close on user scrolling, not the pending scroll/anchor event from revealing an image.
  window.addEventListener('wheel', closeFrameMenu, { passive: true, capture: true })
  window.addEventListener('touchmove', closeFrameMenu, { passive: true, capture: true })
})
onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', outsideFrameMenu)
  window.removeEventListener('keydown', frameMenuKey)
  window.removeEventListener('resize', closeFrameMenu)
  window.removeEventListener('wheel', closeFrameMenu, true)
  window.removeEventListener('touchmove', closeFrameMenu, true)
})
watch(() => props.videoId, closeFrameMenu)
function stamp(t: number) { return `${Math.floor(t / 60).toString().padStart(2, '0')}:${Math.floor(t % 60).toString().padStart(2, '0')}` }
function clickSentence(start: number) {
  // A native text drag ends with a click too. Preserve the selection for Ctrl+C,
  // and keep follow paused so playback cannot scroll the selected text away.
  const selection = rows.value?.ownerDocument.getSelection()
  if (selection && !selection.isCollapsed && rows.value &&
    (rows.value.contains(selection.anchorNode) || rows.value.contains(selection.focusNode))) return
  follow.value = true
  emit('seek', start)
}
// Keep a reading window stable; move only when the active sentence approaches an edge.
// Explicit smooth scrolling leaves wheel/selection scrolling entirely native.
function stopFollowing() {
  if (!follow.value) return
  follow.value = false
  const container = rows.value
  if (container) container.scrollTo({ top: container.scrollTop, behavior: 'instant' })
}
function resumeFollowing() { follow.value = true; query.value = ''; void scroll(true) }
async function scroll(force = false) {
  await nextTick()
  if (!follow.value || query.value || props.active === false) return
  const sentence = rows.value?.querySelector<HTMLElement>('[data-active-fragment]')
  if (sentence && rows.value) {
    const container = rows.value.getBoundingClientRect(), bounds = sentence.getBoundingClientRect()
    const margin = Math.min(80, container.height * .18)
    if (!force && bounds.top >= container.top + margin && bounds.bottom <= container.bottom - margin) return
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    rows.value.scrollTo({ top: rows.value.scrollTop + bounds.top - container.top - container.height / 2 + bounds.height / 2, behavior: reducedMotion ? 'instant' : 'smooth' })
  }
}
watch([() => props.currentSentence, () => props.currentFragment, () => props.active], () => { if (follow.value && !query.value && props.active !== false) void scroll() })
watch(query, () => { if (rows.value) rows.value.scrollTop = 0 })
async function load() {
  if (!props.editable) return
  const videoId = props.videoId
  loaded.value = false; editing.value = -1; status.value = ''; mine.value = []
  error.value = ''
  try { const { data } = await api.get(`/video-study/${videoId}/my-subtitles`); if (videoId !== props.videoId) return; mine.value = data.segments; revision.value = data.revision; loaded.value = true }
  catch { if (videoId === props.videoId) error.value = '修订字幕加载失败'; }
}
watch(() => props.videoId, load)
watch(() => props.segments.length, (size, previous) => { if (size && !previous) void load() })
onMounted(load)
async function save() {
  if (saving.value) return
  saving.value = true; error.value = ''; status.value = '保存中…'
  try { const { data } = await api.put(`/video-study/${props.videoId}/my-subtitles`, { revision: revision.value, texts: mine.value.map(s => s.text) }); revision.value = data.revision; status.value = '已保存' }
  catch (e: any) { error.value = e.response?.data?.detail || '保存失败，修改仍保留在当前窗口'; status.value = '' }
  finally { saving.value = false }
}
async function edit(index: number) {
  if (!props.editable || !loaded.value || saving.value) return
  if (editing.value >= 0 && editing.value !== index) {
    commit()
    if (saving.value) return
  }
  follow.value = false
  editing.value = index; draft.value = source.value[index]!.text
  await nextTick()
  const input = rows.value?.querySelector('textarea')
  input?.focus(); input?.select()
}
function commit() { const i = editing.value; if (i < 0) return; editing.value = -1; if (mine.value[i]?.text !== draft.value) { mine.value[i] = { ...mine.value[i]!, text: draft.value }; void save() } }
</script>
<template>
  <section class="transcript-tool">
    <div class="toolbar"><input v-model="query" type="search" placeholder="搜索字幕…" aria-label="搜索字幕"></div>
    <div class="toolbar"><small><span v-if="paragraphs.length" class="paragraph-count">共 {{ paragraphs.length }} 段 · </span>{{ editable ? '右键句子编辑，自动保存' : '点击片段定位播放' }} {{ status }}</small><button @click="resumeFollowing">{{ follow ? '跟随播放中' : '回到播放位置' }}</button></div>
    <p v-if="error" role="alert">{{ error }} <button @click="mine.length ? save() : load()">重试</button></p>
    <!-- Playback ticks must not rebuild every sentence handler and context menu in a long transcript. -->
    <div ref="rows" class="rows" @wheel.passive="stopFollowing" @touchstart.passive="stopFollowing" @pointerdown.self="stopFollowing" @selectstart="stopFollowing">
      <div v-for="s in visible" :key="s.i" v-memo="[s, currentSentence >= s.first && currentSentence <= s.last ? currentSentence : -1, currentSentence >= s.first && currentSentence <= s.last ? currentFragment : -1, editing >= s.first && editing <= s.last ? editing : -1, editing >= s.first && editing <= s.last ? draft : '']" :data-index="s.i" class="subtitle-row">
        <div class="paragraph-meta"><span class="paragraph-number">第 {{ s.i + 1 }} 段</span><button class="time" :aria-label="`跳转到 ${stamp(s.start)}`" @click="follow = true; emit('seek', s.start)">{{ stamp(s.start) }}</button></div>
        <div class="paragraph-text">
          <template v-for="(part, j) in s.parts" :key="s.first + j">
            <textarea v-if="editing === s.first + j" v-model="draft" rows="3" aria-label="编辑此句字幕" maxlength="5000" @click.stop @blur="commit" @keydown.ctrl.enter.prevent.stop="commit" @keydown.esc.prevent.stop="editing = -1" />
            <span v-else class="sentence" :data-sentence="s.first + j" @dblclick.stop="editable && edit(s.first + j)" v-context-menu.prevent.stop="() => edit(s.first + j)"><span v-for="fragment in seekFragments(part, segments[s.first + j]!, s.chunks[j] || [])" :key="fragment.from" class="seek-fragment" :class="{ 'fragment-active': currentSentence === s.first + j && currentFragment >= 0 && (part.text !== segments[s.first + j]!.text || currentFragment === fragment.from) }" :data-active-fragment="currentSentence === s.first + j && currentFragment >= 0 && (part.text !== segments[s.first + j]!.text || currentFragment === fragment.from) ? 'true' : undefined" role="button" tabindex="0" :data-start="fragment.start" :aria-label="`从 ${stamp(fragment.start)} 播放：${fragment.chunks.map(c => c.text).join('')}`" @click.stop="clickSentence(fragment.start)" @keydown.enter.stop="clickSentence(fragment.start)" @keydown.space.prevent.stop="clickSentence(fragment.start)"><template v-for="(chunk, k) in fragment.chunks" :key="k"><mark v-if="chunk.match" class="search-match">{{ chunk.text }}</mark><template v-else>{{ chunk.text }}</template></template></span>{{ segmentSeparator(part.text, s.parts[j + 1]?.text) }}</span>
          </template>
          <figure v-for="frame in s.frames" :key="frame.id" class="transcript-frame">
            <button class="frame-image" v-context-menu.prevent.stop="(event: MouseEvent) => openFrameMenu(event, frame)" :aria-label="`播放 ${stamp(frame.time)} 保存的画面`" @click="follow = true; emit('seek', frame.time)" @keydown.delete.prevent.stop="emit('deleteFrame', frame)"><img :src="frame.image_url" :alt="`视频画面 ${stamp(frame.time)}`" loading="lazy"><span>{{ stamp(frame.time) }}</span></button>
          </figure>
        </div>
      </div>
      <p v-if="!visible.length">{{ segments.length ? '没有匹配的字幕' : subtitleStatus === 'failed' ? '字幕暂未获取成功，可继续播放；重新导入此视频可重试' : '字幕后台补齐中，可先播放视频' }}</p>
    </div>
    <Teleport to="body">
      <div v-if="frameMenu" ref="frameMenuRoot" class="frame-context-menu" role="menu" @keydown.up.prevent @keydown.down.prevent @keydown.home.prevent @keydown.end.prevent aria-label="图片菜单" :style="{ ...frameMenuTheme, left: frameMenu.x + 'px', top: frameMenu.y + 'px' }" @contextmenu.prevent>
        <button role="menuitem" @click="deleteMenuFrame">删除图片</button>
      </div>
    </Teleport>
  </section>
</template>
<style scoped>
.frame-context-menu{position:fixed;z-index:10000;width:max-content;max-width:calc(100vw - 8px);box-sizing:border-box;padding:4px;border:1px solid var(--reader-border,#dce1e8);border-radius:5px;background:var(--reader-content,#fff);color:var(--reader-text,#273447);box-shadow:0 4px 16px #0002;font-size:13px}.frame-context-menu button{display:block;white-space:nowrap;padding:6px 12px;color:inherit}.frame-context-menu button:hover,.frame-context-menu button:focus-visible{background:var(--reader-hover,#edf2fa);outline:none}

.transcript-frame{margin:10px 0 4px;max-width:420px}.frame-image{display:block;position:relative;width:100%;padding:0;overflow:hidden;border-radius:4px;background:#101418}.frame-image img{display:block;width:100%;height:auto}.frame-image span{position:absolute;right:6px;bottom:5px;padding:1px 5px;border-radius:3px;background:#000b;color:#fff;font:11px/1.6 sans-serif;font-variant-numeric:tabular-nums}.frame-image:focus-visible{outline:2px solid var(--reader-link);outline-offset:2px}

.paragraph-meta{flex:none;display:flex;flex-direction:column;align-items:flex-end;min-width:5ch;line-height:1.7;font-size:11px;color:var(--reader-muted);font-variant-numeric:tabular-nums}.paragraph-number{white-space:nowrap}.paragraph-meta .time{padding:0;line-height:1.7}
.transcript-tool{display:flex;flex-direction:column;flex:1;min-height:0;height:100%;color:var(--reader-text)}.toolbar{display:flex;align-items:center;gap:8px;padding:7px 10px;font-size:12px}.toolbar small{flex:1;color:var(--reader-muted)}input{flex:1;min-width:0;padding:6px;border:1px solid var(--reader-border);background:var(--reader-content);color:inherit}button{border:0;background:transparent;color:var(--reader-link,#46746e);cursor:pointer;font:inherit}.rows{position:relative;flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;padding:4px}.subtitle-row{display:flex;align-items:baseline;gap:10px;padding:12px 9px;line-height:1.95;font-size:14px;}.paragraph-text{flex:1;min-width:0;cursor:text;white-space:pre-wrap;overflow-wrap:anywhere;text-align:justify}.paragraph-text textarea{display:block;width:100%;box-sizing:border-box}.sentence{user-select:text;-webkit-user-select:text;cursor:text;border-radius:3px;box-decoration-break:clone;-webkit-box-decoration-break:clone}.seek-fragment.fragment-active{background:var(--reader-hover);color:var(--reader-link,#46746e)}.seek-fragment{border-radius:3px;box-decoration-break:clone;-webkit-box-decoration-break:clone}.seek-fragment:hover,.seek-fragment:focus-visible{background:var(--reader-active,#dbeafe);color:var(--reader-active-text,#1f5fbe);box-shadow:inset 0 -2px currentColor;outline:none}.search-match{background:#ffe08a;color:#352900;border-radius:2px;padding:0;box-decoration-break:clone;-webkit-box-decoration-break:clone}.time{flex:none;font-size:11px;color:var(--reader-muted);font-variant-numeric:tabular-nums}textarea{flex:1;min-width:0;font:inherit;color:inherit;background:var(--reader-content);border:1px solid var(--reader-border)}p{padding:8px;color:var(--reader-muted);font-size:12px}
</style>
