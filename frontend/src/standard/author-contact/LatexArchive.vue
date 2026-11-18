<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import api from '@/api'

interface Version {
  id: string
  title: string
  pages: number[]
  sourceName: string | null
}

const endpoint = '/admin/author-resume/latex'
const versions = ref<Version[]>([])
const activeId = ref('')
const active = computed(() => versions.value.find(version => version.id === activeId.value))
const listRequest = new AbortController()
const listError = ref(false)
const previews = ref<Record<number, string>>({})
const previewError = ref(false)
const originalDialog = ref<HTMLDialogElement | null>(null)
const originalPreview = ref('')
const originalUrl = ref('')
const originalError = ref(false)
let originalRequest: AbortController | undefined
let originalObjectUrl = ''
const sourceOpen = ref(false)
const source = ref<string | null>(null)
const sourceError = ref(false)

onMounted(async () => {
  try {
    const { data } = await api.get<Version[]>(endpoint, { signal: listRequest.signal })
    versions.value = data
    activeId.value = data[0]?.id ?? ''
  } catch {
    if (!listRequest.signal.aborted) listError.value = true
  }
})
onUnmounted(() => {
  listRequest.abort()
  releaseOriginal()
})

function releaseOriginal() {
  originalRequest?.abort()
  if (originalObjectUrl) URL.revokeObjectURL(originalObjectUrl)
  originalObjectUrl = ''
  originalPreview.value = ''
  originalUrl.value = ''
  originalError.value = false
}

async function showOriginal(page: number) {
  const version = active.value
  const preview = previews.value[page]
  if (!version || !preview || !originalDialog.value) return
  releaseOriginal()
  originalPreview.value = preview
  originalDialog.value.showModal()
  originalDialog.value.querySelector('.original-scroll')?.scrollTo(0, 0)
  const request = new AbortController()
  originalRequest = request
  try {
    const { data } = await api.get<Blob>(`${endpoint}/${version.id}/pages/${page}`, {
      responseType: 'blob', signal: request.signal,
    })
    if (request.signal.aborted) return
    originalObjectUrl = URL.createObjectURL(data)
    const image = new Image()
    image.src = originalObjectUrl
    await image.decode()
    if (!request.signal.aborted) originalUrl.value = image.src
  } catch {
    if (!request.signal.aborted) originalError.value = true
  }
}

function showVersion(id: string) {
  if (id === activeId.value) return
  sourceOpen.value = false
  activeId.value = id
}

watch(active, (version, _, cleanup) => {
  previews.value = {}
  previewError.value = false
  if (!version) return
  const request = new AbortController()
  const urls: string[] = []
  cleanup(() => {
    request.abort()
    urls.forEach(url => URL.revokeObjectURL(url))
  })
  for (const page of version.pages) {
    void api.get<Blob>(`${endpoint}/${version.id}/pages/${page}?size=preview`, {
      responseType: 'blob', signal: request.signal,
    }).then(({ data }) => {
      if (request.signal.aborted) return
      const url = URL.createObjectURL(data)
      urls.push(url)
      previews.value[page] = url
    }).catch(() => {
      if (!request.signal.aborted) previewError.value = true
    })
  }
})

watch([active, sourceOpen], async ([version, open], _, cleanup) => {
  source.value = null
  sourceError.value = false
  if (!open || !version?.sourceName) return
  const request = new AbortController()
  cleanup(() => request.abort())
  try {
    const { data } = await api.get<string>(`${endpoint}/${version.id}/source`, {
      responseType: 'text', signal: request.signal,
    })
    if (!request.signal.aborted) source.value = data
  } catch {
    if (!request.signal.aborted) sourceError.value = true
  }
})

// Match control sequences before comments so that escaped percent signs stay commands.
// Vue renders each token as text, including any HTML-like content in the .tex file.
const tokens = computed(() => {
  const text = source.value ?? ''
  const result: { text: string; kind?: string }[] = []
  let position = 0
  for (const match of text.matchAll(/\\(?:[a-zA-Z@]+\*?|[^\r\n])|%[^\r\n]*|[{}[\]$&]/g)) {
    const index = match.index!
    if (index > position) result.push({ text: text.slice(position, index) })
    const value = match[0]
    result.push({ text: value, kind: value[0] === '\\' ? 'command' : value[0] === '%' ? 'comment' : 'punctuation' })
    position = index + value.length
  }
  if (position < text.length) result.push({ text: text.slice(position) })
  return result
})
</script>

<template>
  <main class="latex-archive">
    <header class="archive-header">
      <h1>LaTeX 简历</h1>
      <nav v-if="versions.length" aria-label="简历版本">
        <button v-for="version in versions" :key="version.id" type="button"
          :aria-pressed="version.id === activeId" @click="showVersion(version.id)">{{ version.title }}</button>
      </nav>
    </header>

    <p v-if="listError" role="alert">简历目录加载失败，请刷新重试。</p>
    <p v-else-if="!active" role="status">正在加载简历…</p>
    <template v-else>
      <div v-if="active.sourceName" class="archive-actions">
        <button class="source-button" type="button" :aria-expanded="sourceOpen" aria-controls="latex-source"
          @click="sourceOpen = !sourceOpen">{{ sourceOpen ? '收起源码' : '查看源码' }}</button>
      </div>
      <p v-else class="source-status">这版仅找到 PDF，暂无对应源码。</p>

      <div class="archive-content" :class="{ 'with-source': sourceOpen }">
        <section class="screenshots" :aria-label="`${active.title}简历截图`">
          <p v-if="previewError" role="alert">部分截图加载失败，请刷新重试。</p>
          <p v-if="!active.pages.length" role="status">暂无截图。</p>
          <div v-for="page in active.pages" :key="`${active.id}-${page}`" class="preview-sheet">
            <button v-if="previews[page]" type="button" class="preview-button" title="查看高清原图"
              :aria-label="`查看第 ${page} 页高清原图`" @click="showOriginal(page)">
              <img :src="previews[page]" :alt="`${active.title} · 第 ${page} 页`" decoding="async">
            </button>
            <p v-else-if="!previewError" role="status">正在加载截图…</p>
          </div>
        </section>

        <aside v-if="active.sourceName" v-show="sourceOpen" id="latex-source" class="source-panel">
          <h2>{{ active.sourceName }}</h2>
          <p v-if="sourceError" role="alert">源码加载失败，请收起后重试。</p>
          <p v-else-if="source === null" role="status">正在加载源码…</p>
          <pre v-else tabindex="0" aria-label="LaTeX 源码"><code><span v-for="(token, index) in tokens" :key="index" :class="token.kind">{{ token.text }}</span></code></pre>
        </aside>
      </div>
    </template>
    <dialog ref="originalDialog" class="original-dialog" aria-label="高清原图" @close="releaseOriginal">
      <form method="dialog" class="original-toolbar">
        <span v-if="originalError" role="alert">高清图加载失败，当前显示预览</span>
        <span v-else role="status">{{ originalUrl ? '' : '正在加载高清图…' }}</span>
        <button type="submit" class="original-close" autofocus>关闭</button>
      </form>
      <div class="original-scroll" tabindex="0" aria-label="简历图片">
        <img v-if="originalPreview" :src="originalUrl || originalPreview" :alt="active?.title ?? '简历'" decoding="async">
      </div>
    </dialog>
  </main>
</template>

<style scoped>
/* The shell owns this scrollbar. Give just this document scroller its own
   compositing layer; decoded previews otherwise stutter on wheel input. */
:global(.page-shell-main > .pane-body:has(> .latex-archive)) { transform: translateZ(0); }
.latex-archive { max-width: 1380px; margin-inline: auto; padding: 24px clamp(14px, 4vw, 44px) 40px; color: #203044; }
.archive-header { border-bottom: 1px solid #dce4ed; }
h1 { margin: 0 0 16px; font-size: 25px; font-weight: 650; }
nav { display: flex; flex-wrap: wrap; gap: 6px 20px; }
nav button, .source-button { cursor: pointer; font: inherit; }
nav button { padding: 8px 1px 9px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: #4e6074; }
nav button[aria-pressed='true'] { border-color: #2c658e; color: #245c85; font-weight: 600; }
.archive-actions, .source-status { margin: 12px 0; }
.source-status { color: #5a6879; font-size: 13px; }
.source-button { border: 1px solid #d4dee8; border-radius: 5px; padding: 5px 10px; background: #f7fafc; color: #245c85; font-size: 13px; }
.archive-content { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; align-items: start; }
.archive-content.with-source { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); }
.screenshots { width: 100%; max-width: 860px; margin-inline: auto; }
.preview-sheet { aspect-ratio: 210 / 297; border: 1px solid #dce4ed; background: white; }
.preview-sheet + .preview-sheet { margin-top: 16px; }
.preview-sheet p { margin: 12px; }
.preview-button { display: block; width: 100%; padding: 0; border: 0; background: transparent; cursor: zoom-in; }
.preview-button img { display: block; width: 100%; height: auto; }
.original-dialog { box-sizing: border-box; width: min(calc(100% - 24px), 1100px); max-width: none; height: 94dvh; max-height: none; padding: 0; border: 0; border-radius: 8px; overflow: hidden; background: white; }
.original-dialog[open] { display: grid; grid-template-rows: auto minmax(0, 1fr); }
.original-dialog::backdrop { background: #172a3d99; }
.original-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 6px 10px 6px 14px; border-bottom: 1px solid #dce4ed; color: #526376; font-size: 13px; }
.original-close { flex: none; padding: 5px 9px; border: 0; border-radius: 4px; background: transparent; color: #203044; cursor: pointer; font: inherit; }
.original-close:hover, .original-close:focus-visible { background: #edf2f7; }
.original-scroll { overflow: auto; overscroll-behavior: contain; scrollbar-gutter: stable; }
.original-dialog img { display: block; width: 100%; height: auto; }
.source-panel { min-width: 0; background: #f7f9fc; border: 1px solid #dce4ed; border-radius: 6px; }
.source-panel h2 { font-size: 13px; margin: 0; padding: 10px 12px; border-bottom: 1px solid #dce4ed; }
.source-panel p { margin: 12px; }
.source-panel pre { margin: 0; padding: 12px; overflow: auto; max-height: 75vh; white-space: pre-wrap; overflow-wrap: anywhere; tab-size: 2; }
.source-panel code { font: 13px/1.65 ui-monospace, Consolas, monospace; }
.command { color: #175da0; }
.comment { color: #467052; }
.punctuation { color: #8b4678; }
@media (max-width: 800px) {
  .archive-content.with-source { grid-template-columns: minmax(0, 1fr); }
}
</style>
