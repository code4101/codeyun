<script setup lang="ts">
import { isAxiosError } from 'axios'
import { nextTick, onBeforeUnmount, ref } from 'vue'
import api from '@/api'
import { resumeDateLabel, type ResumeEntry, type ResumeLane } from './resume'

const props = defineProps<{ entry: ResumeEntry; lane: ResumeLane['key'] }>()
const emit = defineEmits<{ saved: [entry: ResumeEntry] }>()
const card = ref<HTMLElement | null>(null)
const textInput = ref<HTMLTextAreaElement | null>(null)
const draft = ref<{ startDate: string; endDate: string; body: string } | null>(null)
const error = ref('')
const saving = ref(false)
let request: AbortController | undefined
onBeforeUnmount(() => request?.abort())

async function edit() {
  if (draft.value) return
  draft.value = {
    startDate: props.entry.startDate,
    endDate: props.entry.endDate ?? '',
    body: props.entry.paragraphs.join('\n\n'),
  }
  error.value = ''
  await nextTick()
  textInput.value?.focus({ preventScroll: true })
}

async function cancel() {
  if (saving.value) return
  draft.value = null
  await nextTick()
  card.value?.focus({ preventScroll: true })
}

async function save() {
  if (!draft.value || saving.value) return
  const startDate = draft.value.startDate.trim()
  const endDate = draft.value.endDate.trim() || null
  const body = draft.value.body.trim()
  if (!startDate || !body) {
    error.value = '请填写开始时间和正文。'
    return
  }
  if (startDate === props.entry.startDate && endDate === (props.entry.endDate ?? null)
      && body === props.entry.paragraphs.join('\n\n')) {
    await cancel()
    return
  }
  error.value = ''
  saving.value = true
  const controller = new AbortController()
  request = controller
  try {
    const { data } = await api.patch<ResumeEntry>(
      `/admin/author-resume/entries/${props.lane}/${encodeURIComponent(props.entry.id)}`,
      { startDate, endDate, body },
      { signal: controller.signal },
    )
    if (controller.signal.aborted) return
    draft.value = null
    emit('saved', data)
    await nextTick()
    card.value?.focus({ preventScroll: true })
  } catch (failure) {
    if (controller.signal.aborted) return
    const detail = isAxiosError(failure) ? failure.response?.data?.detail : null
    error.value = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? '请检查日期和正文。日期可填年、年/月或年/月/日。'
      : '保存失败，请重试。'
  } finally {
    saving.value = false
    request = undefined
  }
}
</script>
<template>
  <article ref="card" class="entry" :tabindex="draft ? undefined : 0"
    @dblclick="edit" @keydown.enter.self.prevent="edit" @keydown.f2.self.prevent="edit">
    <template v-if="!draft">
      <div class="entry-meta">{{ resumeDateLabel(entry) }}</div>
      <p v-for="(paragraph, index) in entry.paragraphs" :key="index" class="entry-text">{{ paragraph }}</p>
    </template>
    <form v-else class="entry-form" @submit.prevent="save" @keydown.esc.stop.prevent="cancel"
      @keydown.ctrl.enter.prevent="save" @keydown.meta.enter.prevent="save">
      <div class="entry-dates">
        <input v-model="draft.startDate" aria-label="开始时间" placeholder="开始时间" required maxlength="10" :disabled="saving">
        <span aria-hidden="true">—</span>
        <input v-model="draft.endDate" aria-label="结束时间（可选）" placeholder="结束时间（可选）" maxlength="10" :disabled="saving">
      </div>
      <textarea ref="textInput" v-model="draft.body" aria-label="正文" required maxlength="20000" rows="3" :disabled="saving"></textarea>
      <p v-if="error" class="entry-error" role="alert">{{ error }}</p>
      <div class="entry-actions">
        <button type="submit" :disabled="saving">{{ saving ? '保存中…' : '保存' }}</button>
        <button type="button" :disabled="saving" @click="cancel">取消</button>
      </div>
    </form>
  </article>
</template>
<style scoped>
.entry { margin-bottom: 14px; padding-bottom: 12px; border-bottom: 1px solid #e5e9ee; scroll-margin-top: 68px; }
.entry-meta { color: var(--lane-color); font-size: 12px; line-height: 16px; font-variant-numeric: tabular-nums; }
.entry-text { font-size: 15px; line-height: 1.7; color: #233449; margin: 4px 0 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.entry:focus-visible { outline: 2px solid var(--lane-color); outline-offset: 4px; }
.entry-form { display: grid; gap: 6px; }
.entry-dates, .entry-actions { display: flex; align-items: center; gap: 6px; }
.entry-form input, .entry-form textarea, .entry-form button { box-sizing: border-box; border: 1px solid #cbd5e1; border-radius: 4px; padding: 4px 7px; background: white; color: #233449; font: inherit; }
.entry-form input { max-width: 125px; min-width: 0; width: 100%; }
.entry-form textarea { width: 100%; resize: vertical; line-height: 1.6; }
.entry-form button[type='submit'] { border-color: var(--lane-color); color: var(--lane-color); }
.entry-error { margin: 0; color: #b42318; font-size: 13px; }
</style>
