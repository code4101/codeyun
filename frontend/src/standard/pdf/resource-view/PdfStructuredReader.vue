<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import api from '@/api'
import { getPdfReadingPages, type PdfReadingPage, type PdfOutlineEntry } from '@/api/pdfDocuments'
import { structuredBook, structuredPages } from './structuredBook'
import { readingFlow } from './ocrReadingFlow'
import PdfPagePreview from './PdfPagePreview.vue'

const props = defineProps<{ pdfId: number; title: string; author: string; total: number; entries: PdfOutlineEntry[]; revision: string; active: boolean }>()
const emit = defineEmits<{ source: [page: number]; location: [page: number] }>()
const book = computed(() => structuredBook(props.entries, props.total))
const chapters = computed(() => book.value.filter(item => item.level === 0 && /^第\d+章/.test(item.title)))
const patterns = computed(() => book.value.filter(item => item.level >= 2))
const route = useRoute(), router = useRouter()
const selected = ref(Number(route.query.id) === props.pdfId && typeof route.query.entry === 'string' ? route.query.entry : ''), query = ref(''), chapter = ref(''), mode = ref('chapters')
const current = computed(() => book.value.find(item => item.id === selected.value))
const cards = computed(() => (mode.value === 'patterns' ? patterns.value : chapters.value).filter(item => (mode.value !== 'patterns' || !chapter.value || item.chapter?.id === chapter.value) && (!query.value || item.title.toLowerCase().includes(query.value.toLowerCase()))))
const children = computed(() => current.value ? book.value.filter(item => item.parentId === current.value!.id) : [])
const pages = ref<PdfReadingPage[]>([]), busy = ref(false), error = ref(''), next = ref(1)
const flow = computed(() => current.value ? readingFlow(structuredPages(pages.value, current.value)) : [])
const scroll = ref<HTMLElement>(), figures = ref(false), figurePage = ref(1)
const hits = ref<Array<{ page: number; snippet: string }>>([]), searching = ref(false), searchError = ref('')
const visibleHits = ref(20)
let controller: AbortController | undefined, searchController: AbortController | undefined, searchTimer: ReturnType<typeof setTimeout> | undefined
let generation = 0
const cache = new Map<string, PdfReadingPage[]>()
async function loadMore() {
  const item = current.value
  if (!item || busy.value || next.value > item.end) return
  const version = generation, start = next.value, end = Math.min(item.end, start + 23)
  busy.value = true; error.value = ''
  try {
    const key = `${props.pdfId}:${props.revision}:${start}:${end}`
    const batch = cache.get(key) || await getPdfReadingPages(props.pdfId, start, end, controller?.signal)
    if (version !== generation) return
    cache.set(key, batch)
    while (cache.size > 24) cache.delete(cache.keys().next().value!)
    pages.value.push(...batch); next.value = end + 1
  } catch { if (version === generation) error.value = '正文读取失败，请重试' }
  finally { if (version === generation) busy.value = false }
}
function select(id: string) {
  selected.value = id
  const item = book.value.find(node => node.id === id)
  if (item) emit('location', item.page)
}
function navigate(page: number) {
  const target = [...book.value].reverse().find(item => item.page <= page)
  if (target) select(target.id)
}
defineExpose({ navigate, select })
watch(() => [selected.value, current.value?.id, props.pdfId, props.revision, props.active], () => {
  generation++; controller?.abort(); controller = new AbortController()
  pages.value = []; busy.value = false; error.value = ''; figures.value = false
  next.value = current.value?.page ?? 1; figurePage.value = next.value
  scroll.value?.scrollTo(0, 0)
  if (props.active && current.value) void loadMore()
})
watch(selected, id => {
  if (!props.active || Number(route.query.id) !== props.pdfId) return
  const nextQuery = { ...route.query, reading: 'structured', entry: id || undefined }
  void router.replace({ query: nextQuery })
})
watch(() => route.query.entry, id => {
  if (props.active && Number(route.query.id) === props.pdfId) selected.value = typeof id === 'string' ? id : ''
})
watch(query, value => {
  clearTimeout(searchTimer); searchController?.abort(); hits.value = []; visibleHits.value = 20; searching.value = false; searchError.value = ''
  if (value.trim().length < 2) return
  searchTimer = setTimeout(async () => {
    const ctrl = new AbortController(); searchController = ctrl; searching.value = true
    try {
      const { data } = await api.get(`/pdf-documents/${props.pdfId}/search`, { params: { q: value.trim() }, signal: ctrl.signal })
      if (!ctrl.signal.aborted) hits.value = data.pages.map((hit: any) => ({ page: hit.page, snippet: hit.snippet }))
    } catch { if (!ctrl.signal.aborted) searchError.value = '全文搜索暂不可用，请重试' }
    finally { if (!ctrl.signal.aborted) searching.value = false }
  }, 300)
})
const index = computed(() => book.value.findIndex(item => item.id === selected.value))
onBeforeUnmount(() => { controller?.abort(); searchController?.abort(); clearTimeout(searchTimer) })
</script>

<template>
  <div ref="scroll" class="structured-reader">
    <div class="structured-toolbar">
      <button v-if="current" @click="selected = ''">← 全书索引</button>
      <label class="book-search"><span>搜索</span><input v-model="query" placeholder="查找章节、模式或正文" aria-label="搜索本书" /><button v-if="query" @click="query = ''">清除</button></label>
    </div>
    <div v-if="query" class="search-results">
      <h2>目录匹配</h2>
      <button v-for="item in book.filter(item => item.title.toLowerCase().includes(query.toLowerCase()))" :key="item.id" class="result" @click="select(item.id); query = ''">{{ item.title }} <small>第 {{ item.page }} 页</small></button>
      <h2>正文匹配 <small v-if="searching">搜索中…</small></h2>
      <p v-if="searchError" role="alert">{{ searchError }}</p>
      <button v-for="hit in hits.slice(0, visibleHits)" :key="hit.page" class="result" @click="navigate(hit.page); query = ''"><small>第 {{ hit.page }} 页</small><span>{{ hit.snippet }}</span></button>
      <button v-if="hits.length > visibleHits" @click="visibleHits += 20">显示更多结果（共 {{ hits.length }} 页）</button>
      <p v-if="!searching && !hits.length && !searchError">暂无正文匹配</p>
    </div>
    <template v-else-if="!current">
      <header class="book-hero"><span class="eyebrow">结构化阅读 · {{ chapters.length }} 章 · {{ patterns.length }} 个模式</span><h1>{{ title }}</h1><p>{{ author }}</p></header>
      <div class="index-controls"><div role="tablist" aria-label="索引方式"><button :aria-selected="mode === 'chapters'" role="tab" @click="mode = 'chapters'">章节</button><button :aria-selected="mode === 'patterns'" role="tab" @click="mode = 'patterns'">模式索引</button></div><select v-if="mode === 'patterns'" v-model="chapter" aria-label="按章节筛选"><option value="">全部章节</option><option v-for="item in chapters" :key="item.id" :value="item.id">{{ item.title }}</option></select></div>
      <div class="book-cards"><button v-for="item in cards" :key="item.id" class="book-card" @click="select(item.id)"><small>{{ mode === 'patterns' ? item.chapter?.title : `第 ${item.page}—${item.extent} 页` }}</small><h2>{{ item.title }}</h2><span>{{ mode === 'chapters' ? `${book.filter(node => node.level >= 2 && node.chapter?.id === item.id).length} 个模式` : `第 ${item.page} 页` }} →</span></button></div>
    </template>
    <article v-else class="structured-article">
      <nav class="breadcrumbs" aria-label="当前位置"><template v-for="(item, i) in current.path.slice(0, -1)" :key="item.id"><span v-if="i">/</span><button @click="select(item.id)">{{ item.title }}</button></template></nav>
      <header><h1>{{ current.title }}</h1><div class="article-meta"><span>原书第 {{ current.page }} 页起</span><button @click="emit('source', current.page)">打开原始 PDF ↗</button></div></header>
      <nav v-if="children.length" class="child-links" aria-label="本节内容"><button v-for="item in children" :key="item.id" @click="select(item.id)">{{ item.title }}</button></nav>
      <p v-if="busy && !pages.length" role="status">正在读取正文…</p>
      <template v-for="item in flow" :key="item.key"><p v-if="!item.block" class="missing">第 {{ item.page }} 页暂无文字 <button @click="emit('source', item.page)">查看原页</button></p><component v-else :is="item.block.kind === 'heading' ? 'h2' : 'p'" :data-source-page="item.page" :style="{ textIndent: item.block.kind === 'paragraph' ? `${item.block.indent_em || 0}em` : '0' }">{{ item.block.text }}</component></template>
      <p v-if="error" role="alert">{{ error }} <button @click="loadMore">重试</button></p>
      <button v-if="next <= current.end" class="load-more" :disabled="busy" @click="loadMore">{{ busy ? '读取中…' : '继续阅读本节' }}</button>
      <details class="figure-panel" @toggle="figures = ($event.target as HTMLDetailsElement).open"><summary>查看原页与图例</summary><template v-if="figures"><div class="figure-controls"><button :disabled="figurePage <= current.page" @click="figurePage--">上一页</button><span>第 {{ figurePage }} 页</span><button :disabled="figurePage >= current.end" @click="figurePage++">下一页</button><button @click="emit('source', figurePage)">在 PDF 中查看 ↗</button></div><PdfPagePreview :pdf-id="pdfId" :page="figurePage" :revision="revision" :width="Math.min(scroll?.clientWidth ? scroll.clientWidth - 64 : 700, 720)" :height="1000" zoom="page-width" /></template></details>
      <footer class="article-navigation"><button :disabled="index <= 0" @click="select(book[index - 1]!.id)">← 上一节</button><button :disabled="index >= book.length - 1" @click="select(book[index + 1]!.id)">下一节 →</button></footer>
    </article>
  </div>
</template>

<style scoped>
.structured-reader{flex:1;min-height:0;overflow:auto;background:var(--reader-content,#fbfaf7);color:var(--reader-text,#292929);padding:24px clamp(18px,4vw,56px) 56px;font:16px/1.85 system-ui,sans-serif}.structured-toolbar,.index-controls,.figure-controls,.article-meta,.article-navigation,.breadcrumbs{display:flex;align-items:center;gap:16px;flex-wrap:wrap}.structured-toolbar{border-bottom:1px solid var(--reader-border,#ddd);padding-bottom:16px}.book-search{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.book-search input{width:min(340px,60vw);border:1px solid var(--reader-border,#ccc);border-radius:6px;padding:9px 12px;background:var(--reader-content);color:inherit;font:inherit}button,select{font:inherit;color:var(--reader-link,#4d5d8b)}button{cursor:pointer;border:0;background:transparent;text-align:left}button:disabled{opacity:.35;cursor:default}button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid #68619c;outline-offset:3px}.book-hero{padding:32px 0 24px}.eyebrow{color:var(--reader-muted,#777);font-size:13px;letter-spacing:.08em}h1{font-size:clamp(26px,3vw,38px);line-height:1.4;margin:10px 0 12px}.book-hero p{color:var(--reader-muted);margin:0}.index-controls{margin-bottom:24px}.index-controls [role=tablist]{display:flex;gap:20px}.index-controls [aria-selected=true]{border-bottom:2px solid currentColor;color:var(--reader-text);font-weight:600}select{padding:5px;border:1px solid var(--reader-border);background:var(--reader-content);max-width:100%}.book-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:16px;max-width:1100px}.book-card{border:1px solid var(--reader-border,#ddd);border-radius:10px;padding:20px;display:flex;flex-direction:column;align-items:flex-start;gap:10px;background:var(--reader-content);transition:border-color .15s}.book-card:hover{border-color:#8071a3;background:color-mix(in srgb,var(--reader-content) 94%,#8970ad)}.book-card h2{font-size:19px;line-height:1.5;margin:0;color:var(--reader-text)}small,.book-card span{font-size:12px;color:var(--reader-muted,#777)}.structured-article,.search-results{max-width:780px;margin:24px auto}.breadcrumbs{font-size:12px;gap:8px;color:var(--reader-muted)}.breadcrumbs button{padding:0}.structured-article>header{margin:20px 0 30px}.article-meta{font-size:12px;color:var(--reader-muted)}.structured-article>p{margin:0 0 1em;line-height:1.95}.structured-article>h2{font-size:1.2em;margin:1.7em 0 .8em}.child-links{display:flex;flex-wrap:wrap;gap:8px 18px;margin:0 0 26px;padding:18px;background:var(--reader-hover,#f2f0f5);border-radius:8px}.child-links button{font-size:14px}.figure-panel{margin:32px 0;border-top:1px solid var(--reader-border);padding-top:16px;overflow:auto}.figure-panel summary{cursor:pointer;font-size:14px}.figure-controls{font-size:13px;margin:16px 0}.article-navigation{justify-content:space-between;border-top:1px solid var(--reader-border);padding-top:18px;margin-top:32px}.result{display:flex;flex-direction:column;gap:4px;padding:14px 0;border-bottom:1px solid var(--reader-border);width:100%;line-height:1.7}.result span{color:var(--reader-text);font-size:14px}.load-more{padding:12px 0}.missing{color:var(--reader-muted)}@media(max-width:600px){.structured-reader{padding:16px 16px 36px}.book-search input{width:55vw}.structured-article{margin-top:16px}.book-card{padding:16px}}
</style>
