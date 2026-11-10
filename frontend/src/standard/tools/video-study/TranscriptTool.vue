<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import api from '@/api'
import { transcriptParagraphs, segmentSeparator, type Segment } from './transcriptParagraphs'
const props = defineProps<{ videoId: string; segments: Segment[]; current: number; editable?: boolean; active?: boolean }>()
const emit = defineEmits<{ seek: [number] }>()
const mine = ref<Segment[]>([]), revision = ref(0), query = ref(''), follow = ref(true)
const rows = ref<HTMLElement>(), editing = ref(-1), draft = ref(''), status = ref(''), error = ref('')
const saving = ref(false)
const source = computed(() => props.editable ? mine.value : props.segments)
// 修改文字不改变段落归属：两份字幕共用原始时间轴上的段落边界。
const paragraphs = computed(() => transcriptParagraphs(props.segments))
const currentIndex = computed(() => paragraphs.value.findIndex(p => p.start <= props.current && props.current < p.end))
const visible = computed(() => paragraphs.value.map((p, i) => ({ ...p, i, parts: source.value.slice(p.first, p.last + 1) })).filter(p => p.parts.map(s => s.text).join('').toLowerCase().includes(query.value.trim().toLowerCase())))
function stamp(t: number) { return `${Math.floor(t / 60).toString().padStart(2, '0')}:${Math.floor(t % 60).toString().padStart(2, '0')}` }
async function scroll() {
  await nextTick()
  const row = rows.value?.querySelector<HTMLElement>(`[data-index="${currentIndex.value}"]`)
  if (row && rows.value) rows.value.scrollTo({ top: row.offsetTop - rows.value.clientHeight / 2 + row.clientHeight / 2 })
}
watch([currentIndex, () => props.active], () => { if (follow.value && !query.value && props.active !== false) void scroll() })
watch(query, () => { if (rows.value) rows.value.scrollTop = 0 })
async function load() {
  if (!props.editable) return
  error.value = ''
  try { const { data } = await api.get(`/video-study/${props.videoId}/my-subtitles`); mine.value = data.segments; revision.value = data.revision }
  catch { error.value = '我的字幕加载失败'; }
}
watch(() => props.videoId, load)
onMounted(load)
async function save() {
  if (saving.value) return
  saving.value = true; error.value = ''; status.value = '保存中…'
  try { const { data } = await api.put(`/video-study/${props.videoId}/my-subtitles`, { revision: revision.value, texts: mine.value.map(s => s.text) }); revision.value = data.revision; status.value = '已保存' }
  catch (e: any) { error.value = e.response?.data?.detail || '保存失败，修改仍保留在当前窗口'; status.value = '' }
  finally { saving.value = false }
}
function edit(index: number) { if (!saving.value) { editing.value = index; draft.value = source.value[index]!.text } }
function commit() { const i = editing.value; if (i < 0) return; editing.value = -1; if (mine.value[i]?.text !== draft.value) { mine.value[i] = { ...mine.value[i]!, text: draft.value }; void save() } }
</script>
<template>
  <section class="transcript-tool">
    <div class="toolbar"><input v-model="query" type="search" placeholder="搜索字幕…" aria-label="搜索字幕"><span>{{ visible.length }} 段</span></div>
    <div class="toolbar"><small>{{ editable ? '双击文字修改，自动保存' : '段落阅读' }} {{ status }}</small><button @click="follow = true; query = ''; scroll()">{{ follow ? '跟随播放中' : '回到播放位置' }}</button></div>
    <p v-if="error" role="alert">{{ error }} <button @click="mine.length ? save() : load()">重试</button></p>
    <div ref="rows" class="rows" @wheel.passive="follow = false" @touchmove.passive="follow = false">
      <div v-for="s in visible" :key="s.i" :data-index="s.i" class="subtitle-row" :class="{ active: currentIndex === s.i }">
        <button class="time" :aria-label="`跳转到 ${stamp(s.start)}`" @click="follow = true; emit('seek', s.start)">{{ stamp(s.start) }}</button>
        <div class="paragraph-text">
          <template v-for="(part, j) in s.parts" :key="s.first + j">
            <textarea v-if="editing === s.first + j" v-model="draft" rows="3" aria-label="编辑我的字幕" @click.stop @blur="commit" @keydown.ctrl.enter.stop="commit" @keydown.esc.stop="editing = -1" />
            <span v-else class="sentence" role="button" tabindex="0" :data-start="part.start" :aria-label="`从 ${stamp(part.start)} 播放：${part.text}`" @click.stop="follow = true; emit('seek', part.start)" @keydown.enter.stop="follow = true; emit('seek', part.start)" @dblclick.stop="editable && edit(s.first + j)">{{ part.text }}{{ segmentSeparator(part.text, s.parts[j + 1]?.text) }}</span>
          </template>
        </div>
      </div>
      <p v-if="!visible.length">没有匹配的字幕</p>
    </div>
  </section>
</template>
<style scoped>
.transcript-tool{display:flex;flex-direction:column;flex:1;min-height:0;height:100%;color:var(--reader-text)}.toolbar{display:flex;align-items:center;gap:8px;padding:7px 10px;font-size:12px}.toolbar small{flex:1;color:var(--reader-muted)}input{flex:1;min-width:0;padding:6px;border:1px solid var(--reader-border);background:var(--reader-content);color:inherit}button{border:0;background:transparent;color:var(--reader-link,#46746e);cursor:pointer;font:inherit}.rows{position:relative;flex:1;min-height:0;overflow:auto;padding:4px}.subtitle-row{display:flex;align-items:baseline;gap:12px;padding:12px 9px;line-height:1.95;font-size:14px;border-left:3px solid transparent}.paragraph-text{flex:1;min-width:0;cursor:pointer;white-space:pre-wrap;overflow-wrap:anywhere;text-align:justify}.paragraph-text textarea{display:block;width:100%;box-sizing:border-box}.subtitle-row.active{background:var(--reader-hover);border-color:var(--reader-link,#46746e)}.time{flex:none;font-size:11px;color:var(--reader-muted);font-variant-numeric:tabular-nums}textarea{flex:1;min-width:0;font:inherit;color:inherit;background:var(--reader-content);border:1px solid var(--reader-border)}p{padding:8px;color:var(--reader-muted);font-size:12px}
</style>
