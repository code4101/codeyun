<script setup lang="ts">
import { isAxiosError } from 'axios'
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { uploadDataImage } from '@/components/rich-text/plateImageUpload'
import api from '@/api'
import { renderRichTextDocument } from '@/components/rich-text/document'
import type { ResumeEntry, ResumeLane } from './resume'
import { postResumeImage, useResumeImages } from './resumeImages'
import ResumeImageDialog from './ResumeImageDialog.vue'
import ResumeDateLabel from './ResumeDateLabel.vue'

const PlateEditor = defineAsyncComponent(() => import('@/components/PlateEditor.vue'))

const props = defineProps<{ entry: ResumeEntry; lane: ResumeLane['key']; entryId: string; reverse: boolean }>()
type DateKey = 'startDate' | 'endDate'
const dateKeys = computed<DateKey[]>(() => props.entry.startDate === props.entry.endDate ? ['startDate']
  : props.reverse ? ['endDate', 'startDate'] : ['startDate', 'endDate'])
const dateLabel = (key: DateKey) => dateKeys.value.length === 1 ? '日期' : key === 'startDate' ? '开始时间' : '结束时间'
const shownDate = (key: DateKey) => draft.value?.[key] ?? props.entry[key]
const emit = defineEmits<{ saved: [entry: ResumeEntry] }>()
const card = ref<HTMLElement | null>(null)
const reading = ref<HTMLElement | null>(null)
const editorHeight = ref(0)
const editorReady = ref(false)
let editorSize: ResizeObserver | undefined
const originalDialog = ref<InstanceType<typeof ResumeImageDialog> | null>(null)
const editor = ref<{ getMarkdown: () => string } | null>(null)
const draft = ref<{ startDate: string; endDate: string; body: string } | null>(null)
const error = ref('')
const saving = ref(false)
const uploading = ref(false)
let request: AbortController | undefined
const imageUploads = new Set<AbortController>()
let observer: IntersectionObserver | undefined
onBeforeUnmount(() => {
  editorSize?.disconnect()
  observer?.disconnect()
  request?.abort()
  imageUploads.forEach(request => request.abort())
})

const bodyMarkdown = computed(() => props.entry.paragraphs.join('\n\n'))
function render(content: string) {
  return renderRichTextDocument({
    id: props.entry.id, title: props.entry.title, content, format: 'markdown',
    capabilities: { canEdit: false },
  })
}
const bodyHtml = computed(() => render(bodyMarkdown.value))
// Segment only the display copy. Inline spans keep Chinese words together
// while leaving textContent, Markdown formatting, and explicit breaks intact.
const { Segmenter } = Intl as typeof Intl & {
  Segmenter?: new (locale: string, options: { granularity: 'word' }) => {
    segment: (text: string) => Iterable<{ segment: string }>
  }
}
const segmenter = Segmenter ? new Segmenter('zh-CN', { granularity: 'word' }) : null
const readingHtml = computed(() => {
  if (!segmenter) return bodyHtml.value
  const template = document.createElement('template')
  template.innerHTML = bodyHtml.value
  const walker = document.createTreeWalker(template.content, NodeFilter.SHOW_TEXT)
  const nodes: Text[] = []
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (node.parentElement?.closest('p, li') && !node.parentElement.closest('pre, code, .katex, button')
        && /\p{Script=Han}/u.test(node.data)) nodes.push(node)
  }
  for (const node of nodes) {
    const fragment = document.createDocumentFragment()
    for (const { segment } of segmenter.segment(node.data)) {
      if (/^\p{Script=Han}{2,8}$/u.test(segment)) {
        const word = document.createElement('span')
        word.className = 'reading-word'
        word.textContent = segment
        fragment.append(word)
      } else {
        fragment.append(segment)
      }
    }
    node.replaceWith(fragment)
  }
  return template.innerHTML
})
const hasLatex = computed(() => bodyHtml.value.includes('/api/admin/author-resume/latex/'))
const loadLatex = ref(false)
onMounted(() => {
  if (!hasLatex.value || !card.value || typeof IntersectionObserver === 'undefined') {
    loadLatex.value = true
    return
  }
  observer = new IntersectionObserver(entries => {
    if (!entries.some(entry => entry.isIntersecting)) return
    loadLatex.value = true
    observer?.disconnect()
  }, { rootMargin: '220px' })
  observer.observe(card.value)
})
const images = useResumeImages()
const editing = computed(() => !!draft.value)
watch([bodyHtml, editing, loadLatex], ([body, edit, visible]) => images.sync(body, edit || visible), { immediate: true })
function openImage(event: MouseEvent) {
  const button = (event.target as HTMLElement).closest<HTMLButtonElement>('.latex-zoom')
  const path = button?.dataset.latexPage
  if (!button || !path || !images.isLatexPage(path)) return
  const image = button.querySelector('img')
  void originalDialog.value?.show(path, image?.getAttribute('src') ?? '', image?.alt ?? '')
}

function editBody(event: MouseEvent) {
  if (!(event.target as HTMLElement).closest('button, a')) edit()
}

async function uploadImage(dataUrl: string) {
  const controller = new AbortController()
  imageUploads.add(controller)
  uploading.value = true
  try {
    return await uploadDataImage(dataUrl, async form => ({
      errno: 0, data: { url: await postResumeImage(form, controller.signal) },
    }))
  } finally {
    imageUploads.delete(controller)
    uploading.value = imageUploads.size > 0
  }
}

function edit() {
  if (draft.value || saving.value) return
  editorHeight.value = reading.value?.getBoundingClientRect().height ?? 0
  editorReady.value = false
  draft.value = {
    startDate: props.entry.startDate,
    endDate: props.entry.endDate,
    body: bodyMarkdown.value,
  }
  error.value = ''
}

function commitDate(key: DateKey, value: string) {
  if (saving.value) return
  const dates = { startDate: shownDate('startDate'), endDate: shownDate('endDate') }
  dates[key] = value
  // A single date represents a point: move both endpoints together.
  if (dateKeys.value.length === 1) dates.endDate = value
  if (!value) {
    error.value = '请输入日期，例如 2011/9 或 2011/9/3。'
    return
  }
  if (draft.value) {
    Object.assign(draft.value, dates)
    error.value = ''
  }
  else if (dates.startDate !== props.entry.startDate || dates.endDate !== props.entry.endDate) {
    void persist(dates.startDate, dates.endDate, bodyMarkdown.value)
  }
}

async function fitEditor(root: HTMLElement) {
  const source = reading.value
  if (!source) return
  const style = getComputedStyle(source)
  // The shared editor exposes its same-origin content root. Only this instance
  // gets the typography and natural height of the surrounding timeline.
  Object.assign(root.style, {
    height: 'auto', minHeight: style.lineHeight, flex: 'none', padding: '0',
    fontFamily: style.fontFamily, fontSize: style.fontSize, lineHeight: style.lineHeight,
    textAlign: style.textAlign, color: style.color, background: 'transparent',
    whiteSpace: 'normal', overflowWrap: 'anywhere',
  })
  const doc = root.ownerDocument
  doc.documentElement.style.background = doc.body.style.background = 'transparent'
  const rules = doc.createElement('style')
  rules.textContent = `
    [data-slate-editor] > [data-slate-node="element"] { margin-block: 0; }
    [data-slate-editor] > [data-slate-node="element"] + [data-slate-node="element"] { margin-block-start: 6px; }
    [data-slate-editor] p { line-height: inherit; text-wrap: balance; }
    [data-slate-editor] [data-slate-string] { white-space: inherit; }
  `
  doc.head.append(rules)
  const measure = () => { editorHeight.value = Math.ceil(root.getBoundingClientRect().height) }
  measure()
  editorSize?.disconnect()
  error.value = ''
  editorSize = new ResizeObserver(measure)
  editorSize.observe(root)
  editorReady.value = true
  await nextTick()
  if (draft.value && root.isConnected) root.focus({ preventScroll: true })
}

async function cancel() {
  if (saving.value) return
  imageUploads.forEach(request => request.abort())
  editorSize?.disconnect()
  draft.value = null
  await nextTick()
  card.value?.focus({ preventScroll: true })
}

async function save() {
  if (!draft.value || saving.value || uploading.value) return
  const startDate = draft.value.startDate.trim()
  const endDate = draft.value.endDate.trim()
  let body: string
  try {
    if (!editor.value) throw new Error('正文编辑器尚未就绪')
    body = editor.value.getMarkdown()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : '读取正文失败'
    return
  }
  if (!startDate || !endDate || !body.trim()) {
    error.value = '请填写开始时间、结束时间和正文。'
    return
  }
  if (startDate === props.entry.startDate && endDate === props.entry.endDate
      && body === bodyMarkdown.value) {
    await cancel()
    return
  }
  await persist(startDate, endDate, body)
}

async function persist(startDate: string, endDate: string, body: string) {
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
    editorSize?.disconnect()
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
  <section>
    <ResumeDateLabel :value="shownDate(dateKeys[0]!)" :label="dateLabel(dateKeys[0]!)" :disabled="saving"
      @commit="commitDate(dateKeys[0]!, $event)" />
    <article :id="entryId" ref="card" class="entry" :tabindex="draft ? undefined : 0"
    @keydown.enter.self.prevent="edit" @keydown.f2.self.prevent="edit">
    <div v-if="!editorReady || !draft" ref="reading" class="entry-text" :class="{ 'entry-loading': draft }"
      :inert="!!draft" @click="openImage" @dblclick="editBody" v-html="images.display(readingHtml)"></div>
    <form v-if="draft" class="entry-form" :class="{ 'entry-form-loading': !editorReady }"
      @submit.prevent="save" @keydown.esc.stop.prevent="cancel"
      @keydown.ctrl.enter.prevent="save" @keydown.meta.enter.prevent="save">
      <div class="entry-editor" :style="{ height: `${Math.max(editorHeight, 26)}px` }" :inert="saving">
        <PlateEditor ref="editor" :model-value="draft.body" markdown hide-toolbar
          :image-uploader="uploadImage" :image-previews="images.previews.value" @ready="fitEditor" @save="save" @cancel="cancel" />
      </div>
      <div class="entry-actions">
        <button type="submit" :disabled="!editorReady || saving || uploading">{{ uploading ? '图片上传中…' : saving ? '保存中…' : '保存' }}</button>
        <button type="button" :disabled="saving" @click="cancel">取消</button>
      </div>
    </form>
    <p v-if="error" class="entry-error" role="alert">{{ error }}</p>
    <ResumeImageDialog v-if="hasLatex" ref="originalDialog" />
    </article>
    <ResumeDateLabel v-if="dateKeys[1]" :value="shownDate(dateKeys[1])" :label="dateLabel(dateKeys[1])" :disabled="saving"
      @commit="commitDate(dateKeys[1]!, $event)" />
  </section>
</template>
<style scoped>
.entry { position: relative; scroll-margin-top: 68px; }
.entry-text { font-size: 15px; line-height: var(--resume-line-height); color: #233449; overflow-wrap: anywhere; }
.entry-text > :deep(*) { margin-block: 0; }
.entry-text > :deep(* + *) { margin-block-start: 6px; }
/* Browser-only wrapping: keep authored Markdown and explicit breaks intact. */
.entry-text :deep(p), .entry-text :deep(li) {
  line-break: strict;
  word-break: auto-phrase;
  text-wrap: pretty;
  text-wrap: balance;
}
.entry-text :deep(.reading-word) { white-space: nowrap; }
.entry-text :deep(img) { max-width: 100%; height: auto; vertical-align: middle; }
.entry-text :deep(.latex-zoom) { display: inline-block; width: min(100%, 112px); padding: 0; border: 1px solid #dce4ed; background: white; cursor: zoom-in; }
.entry-text :deep(.latex-thumbnail) { display: block; width: 100%; aspect-ratio: 210 / 297; object-fit: contain; }
.entry-text :deep(.latex-thumbnail:not([src])) { visibility: hidden; }
.entry-text :deep(pre) { overflow-x: auto; white-space: pre; }
.entry-editor { min-width: 0; }
.entry-editor :deep(.plate-body-editor), .entry-editor :deep(iframe) { min-height: 0; background: transparent; }
.entry-form-loading .entry-editor { position: absolute; inset: 0 0 auto; }
.entry-form-loading .entry-editor :deep(iframe) { opacity: 0; }
.entry-loading { margin-bottom: 6px; }
.entry:focus-visible { outline: 2px solid var(--lane-color); outline-offset: 4px; }
.entry-form { display: grid; gap: 6px; text-align: start; }
.entry-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.entry-actions button { box-sizing: border-box; border: 1px solid #cbd5e1; border-radius: 4px; padding: 4px 7px; background: white; color: #233449; font: inherit; }
.entry-form button[type='submit'] { border-color: var(--lane-color); color: var(--lane-color); }
.entry-error { margin: 0; color: #b42318; font-size: 13px; }
</style>
