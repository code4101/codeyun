<script setup lang="ts">
import { isAxiosError } from 'axios'
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import type { ToolbarNames, UploadImgCallBack } from 'md-editor-v3'
import api from '@/api'
import { renderRichTextDocument } from '@/components/rich-text/document'
import type { ResumeEntry, ResumeLane } from './resume'
import { uploadResumeImage, useResumeImages } from './resumeImages'

const MarkdownEditor = defineAsyncComponent(() => import('@/components/MarkdownEditor.vue'))
const toolbars: ToolbarNames[] = ['bold', 'italic', 'strikeThrough', 'unorderedList', 'orderedList', 'code', 'link', 'image', 'preview']

const props = defineProps<{ entry: ResumeEntry; lane: ResumeLane['key'] }>()
const emit = defineEmits<{ saved: [entry: ResumeEntry] }>()
const card = ref<HTMLElement | null>(null)
const editor = ref<{ rerender: () => void } | null>(null)
const draft = ref<{ startDate: string; endDate: string; body: string } | null>(null)
const error = ref('')
const saving = ref(false)
const uploading = ref(false)
let request: AbortController | undefined
let imageUpload: AbortController | undefined
onBeforeUnmount(() => {
  request?.abort()
  imageUpload?.abort()
})

const bodyMarkdown = computed(() => props.entry.paragraphs.join('\n\n'))
function render(content: string) {
  return renderRichTextDocument({
    id: props.entry.id, title: props.entry.title, content, format: 'markdown',
    capabilities: { canEdit: false },
  })
}
const bodyHtml = computed(() => render(bodyMarkdown.value))
const draftImages = computed(() => draft.value?.body.includes('/author-resume/images/') ? render(draft.value.body) : '')
const images = useResumeImages(() => editor.value?.rerender())
watch([bodyHtml, draftImages], ([body, editing]) => images.sync(body, editing), { immediate: true })

async function uploadImage(files: File[], insert: UploadImgCallBack) {
  if (!draft.value || saving.value || uploading.value) return
  error.value = ''
  uploading.value = true
  const controller = new AbortController()
  imageUpload = controller
  try {
    const urls = await Promise.all(files.map(file => uploadResumeImage(file, controller.signal)))
    if (!controller.signal.aborted) insert(urls)
  } catch (failure) {
    if (controller.signal.aborted) return
    const detail = isAxiosError(failure) ? failure.response?.data?.detail : null
    error.value = typeof detail === 'string' ? detail : '图片上传失败，请重试。'
  } finally {
    if (imageUpload === controller) {
      uploading.value = false
      imageUpload = undefined
    }
  }
}

function edit() {
  if (draft.value) return
  draft.value = {
    startDate: props.entry.startDate,
    endDate: props.entry.endDate,
    body: bodyMarkdown.value,
  }
  error.value = ''
}

async function cancel() {
  if (saving.value) return
  imageUpload?.abort()
  imageUpload = undefined
  uploading.value = false
  draft.value = null
  await nextTick()
  card.value?.focus({ preventScroll: true })
}

async function save() {
  if (!draft.value || saving.value || uploading.value) return
  const startDate = draft.value.startDate.trim()
  const endDate = draft.value.endDate.trim()
  const body = draft.value.body.trim()
  if (!startDate || !endDate || !body) {
    error.value = '请填写开始时间、结束时间和正文。'
    return
  }
  if (startDate === props.entry.startDate && endDate === props.entry.endDate
      && body === bodyMarkdown.value) {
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
    emit('saved', data)
    draft.value = null
    await nextTick()
    card.value?.focus({ preventScroll: true })
  } catch (failure) {
    if (controller.signal.aborted) return
    const detail = isAxiosError(failure) ? failure.response?.data?.detail : null
    error.value = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? '日期可填年、年/月或年/月/日，正文最多 20000 字。'
      : '保存失败，请重试。'
  } finally {
    saving.value = false
    request = undefined
  }
}
</script>
<template>
  <article ref="card" class="entry" :tabindex="draft ? undefined : 0"
    @keydown.enter.self.prevent="edit" @keydown.f2.self.prevent="edit">
    <div v-if="!draft" class="entry-text" @dblclick="edit" v-html="images.display(bodyHtml)"></div>
    <form v-else class="entry-form" @submit.prevent="save" @keydown.esc.stop.prevent="cancel"
      @keydown.ctrl.enter.prevent="save" @keydown.meta.enter.prevent="save">
      <div class="entry-dates">
        <input v-model="draft.startDate" aria-label="开始时间" placeholder="开始时间" required maxlength="10" :disabled="saving">
        <span aria-hidden="true">—</span>
        <input v-model="draft.endDate" aria-label="结束时间" placeholder="结束时间" required maxlength="10" :disabled="saving">
      </div>
      <div class="entry-editor">
        <MarkdownEditor ref="editor" v-model="draft.body" auto-focus :read-only="saving"
          :toolbars="toolbars" :upload-image="uploadImage" :sanitize="images.preview" @save="save" />
      </div>
      <p v-if="error" class="entry-error" role="alert">{{ error }}</p>
      <div class="entry-actions">
        <button type="submit" :disabled="saving || uploading">{{ uploading ? '图片上传中…' : saving ? '保存中…' : '保存' }}</button>
        <button type="button" :disabled="saving" @click="cancel">取消</button>
      </div>
    </form>
  </article>
</template>
<style scoped>
.entry { scroll-margin-top: 68px; }
.entry-text { font-size: 15px; line-height: var(--resume-line-height); color: #233449; overflow-wrap: anywhere; }
.entry-text > :deep(*) { margin-block: 0; }
.entry-text > :deep(* + *) { margin-block-start: 6px; }
.entry-text :deep(img) { max-width: 100%; height: auto; vertical-align: middle; }
.entry-text :deep(pre) { overflow-x: auto; white-space: pre; }
.entry-editor { height: 324px; min-width: 0; }
.entry:focus-visible { outline: 2px solid var(--lane-color); outline-offset: 4px; }
.entry-form { display: grid; gap: 6px; text-align: start; }
.entry-dates, .entry-actions { display: flex; align-items: center; gap: 6px; }
.entry-form input, .entry-actions button { box-sizing: border-box; border: 1px solid #cbd5e1; border-radius: 4px; padding: 4px 7px; background: white; color: #233449; font: inherit; }
.entry-form input { max-width: 125px; min-width: 0; width: 100%; }
.entry-form button[type='submit'] { border-color: var(--lane-color); color: var(--lane-color); }
.entry-error { margin: 0; color: #b42318; font-size: 13px; }
</style>
