<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import api from '@/api'
import { transcriptParagraphs, segmentSeparator, type Segment } from './transcriptParagraphs'
import { transcriptSearch } from './transcriptSearch'
const props = defineProps<{ videoId: string; segments: Segment[]; subtitleStatus?: string; current: number; editable?: boolean; active?: boolean }>()
const emit = defineEmits<{ seek: [number] }>()
const mine = ref<Segment[]>([]), revision = ref(0), query = ref(''), follow = ref(true)
const rows = ref<HTMLElement>(), editing = ref(-1), draft = ref(''), status = ref(''), error = ref('')
const saving = ref(false)
const loaded = ref(false)
const source = computed(() => props.editable && loaded.value ? mine.value : props.segments)
// 修改文字不改变段落归属：两份字幕共用原始时间轴上的段落边界。
const paragraphs = computed(() => transcriptParagraphs(props.segments))
const currentSentence = computed(() => source.value.findIndex(s => s.start <= props.current && props.current < s.end))
const visible = computed(() => paragraphs.value.map((p, i) => {
  const parts = source.value.slice(p.first, p.last + 1)
  return { ...p, i, parts, chunks: transcriptSearch(parts.map(s => s.text), query.value) }
}).filter(p => !query.value.trim() || p.chunks.some(chunks => chunks.some(c => c.match))))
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
async function scroll() {
  await nextTick()
  const sentence = rows.value?.querySelector<HTMLElement>(`[data-sentence="${currentSentence.value}"]`)
  if (sentence && rows.value) {
    const container = rows.value.getBoundingClientRect(), bounds = sentence.getBoundingClientRect()
    rows.value.scrollTo({ top: rows.value.scrollTop + bounds.top - container.top - container.height / 2 + bounds.height / 2 })
  }
}
watch([currentSentence, () => props.active], () => { if (follow.value && !query.value && props.active !== false) void scroll() })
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
    <div class="toolbar"><input v-model="query" type="search" placeholder="搜索字幕…" aria-label="搜索字幕"><span>{{ visible.length }} 段</span></div>
    <div class="toolbar"><small>{{ editable ? '右键句子编辑，自动保存' : '点击句子定位播放' }} {{ status }}</small><button @click="follow = true; query = ''; scroll()">{{ follow ? '跟随播放中' : '回到播放位置' }}</button></div>
    <p v-if="error" role="alert">{{ error }} <button @click="mine.length ? save() : load()">重试</button></p>
    <div ref="rows" class="rows" @wheel.passive="follow = false" @touchmove.passive="follow = false" @selectstart="follow = false">
      <div v-for="s in visible" :key="s.i" :data-index="s.i" class="subtitle-row">
        <button class="time" :aria-label="`跳转到 ${stamp(s.start)}`" @click="follow = true; emit('seek', s.start)">{{ stamp(s.start) }}</button>
        <div class="paragraph-text">
          <template v-for="(part, j) in s.parts" :key="s.first + j">
            <textarea v-if="editing === s.first + j" v-model="draft" rows="3" aria-label="编辑此句字幕" maxlength="5000" @click.stop @blur="commit" @keydown.ctrl.enter.prevent.stop="commit" @keydown.esc.prevent.stop="editing = -1" />
            <span v-else class="sentence" :class="{ 'sentence-active': currentSentence === s.first + j }" role="button" tabindex="0" :data-sentence="s.first + j" :data-start="part.start" :aria-current="currentSentence === s.first + j ? 'true' : undefined" :title="`从 ${stamp(part.start)} 播放`" :aria-label="`从 ${stamp(part.start)} 播放：${part.text}`" @click.stop="clickSentence(part.start)" @keydown.enter.stop="follow = true; emit('seek', part.start)" @keydown.space.prevent.stop="follow = true; emit('seek', part.start)" @dblclick.stop="editable && edit(s.first + j)" v-context-menu.prevent.stop="() => edit(s.first + j)"><template v-for="(chunk, k) in s.chunks[j]" :key="k"><mark v-if="chunk.match" class="search-match">{{ chunk.text }}</mark><template v-else>{{ chunk.text }}</template></template>{{ segmentSeparator(part.text, s.parts[j + 1]?.text) }}</span>
          </template>
        </div>
      </div>
      <p v-if="!visible.length">{{ segments.length ? '没有匹配的字幕' : subtitleStatus === 'failed' ? '字幕暂未获取成功，可继续播放；重新导入此视频可重试' : '字幕后台补齐中，可先播放视频' }}</p>
    </div>
  </section>
</template>
<style scoped>
.transcript-tool{display:flex;flex-direction:column;flex:1;min-height:0;height:100%;color:var(--reader-text)}.toolbar{display:flex;align-items:center;gap:8px;padding:7px 10px;font-size:12px}.toolbar small{flex:1;color:var(--reader-muted)}input{flex:1;min-width:0;padding:6px;border:1px solid var(--reader-border);background:var(--reader-content);color:inherit}button{border:0;background:transparent;color:var(--reader-link,#46746e);cursor:pointer;font:inherit}.rows{position:relative;flex:1;min-height:0;overflow:auto;padding:4px}.subtitle-row{display:flex;align-items:baseline;gap:12px;padding:12px 9px;line-height:1.95;font-size:14px;}.paragraph-text{flex:1;min-width:0;cursor:text;white-space:pre-wrap;overflow-wrap:anywhere;text-align:justify}.paragraph-text textarea{display:block;width:100%;box-sizing:border-box}.sentence{user-select:text;-webkit-user-select:text;cursor:text;border-radius:3px;box-decoration-break:clone;-webkit-box-decoration-break:clone}.sentence.sentence-active{background:var(--reader-hover);color:var(--reader-link,#46746e)}.sentence:hover,.sentence:focus-visible{background:var(--reader-active,#dbeafe);color:var(--reader-active-text,#1f5fbe);box-shadow:inset 0 -2px currentColor;outline:none}.search-match{background:#ffe08a;color:#352900;border-radius:2px;padding:0;box-decoration-break:clone;-webkit-box-decoration-break:clone}.time{flex:none;font-size:11px;color:var(--reader-muted);font-variant-numeric:tabular-nums}textarea{flex:1;min-width:0;font:inherit;color:inherit;background:var(--reader-content);border:1px solid var(--reader-border)}p{padding:8px;color:var(--reader-muted);font-size:12px}
</style>
