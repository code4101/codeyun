<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getPdfReadingPages, type PdfReadingPage, type PdfOutlineEntry } from '@/api/pdfDocuments'
import { groupReadingFigures, structuredBook, structuredPages } from './structuredBook'
import { readingFlow } from './ocrReadingFlow'
import PdfPagePreview from './PdfPagePreview.vue'

const props = defineProps<{ pdfId: number; total: number; entries: PdfOutlineEntry[]; revision: string; active: boolean }>()
const emit = defineEmits<{ source: [page: number]; location: [page: number] }>()
const route = useRoute()
const router = useRouter()
const book = computed(() => structuredBook(props.entries, props.total))
const selected = ref('')
const current = computed(() => book.value.find(item => item.id === selected.value))
const index = computed(() => book.value.findIndex(item => item.id === selected.value))
const previous = computed(() => book.value[index.value - 1])
const following = computed(() => book.value[index.value + 1])
const pages = ref<PdfReadingPage[]>([])
const busy = ref(false)
const error = ref('')
const next = ref(1)
const flow = computed(() => current.value ? readingFlow(structuredPages(pages.value, current.value)) : [])
const groups = computed(() => groupReadingFigures(flow.value))
const headings = computed(() => flow.value.filter(item => item.block?.kind === 'heading')
  .map(item => ({ id: item.key, title: item.block!.text, level: 2 })))
const scroll = ref<HTMLElement>()
const activeHeading = ref('')
const matchKey = ref('')
const pendingMatch = ref<{ page: number; blockId?: string }>()
const figures = ref(false)
const openFigures = ref<Record<string, boolean>>({})
const figurePage = ref(1)
let controller: AbortController | undefined
let navigation = 0
const cache = new Map<string, PdfReadingPage[]>()

async function readPages(start: number, end: number, signal?: AbortSignal) {
  const key = JSON.stringify([props.pdfId, props.revision, start, end])
  const cached = cache.get(key)
  if (cached) return cached
  const batch = await getPdfReadingPages(props.pdfId, start, end, signal)
  cache.set(key, batch)
  if (cache.size > 24) cache.delete(cache.keys().next().value!)
  return batch
}

async function loadMore() {
  if (!current.value || busy.value || next.value > current.value.end) return
  const request = controller
  const start = next.value
  const end = Math.min(current.value.end, start + 23)
  busy.value = true
  error.value = ''
  try {
    const batch = await readPages(start, end, request?.signal)
    if (request !== controller) return
    pages.value.push(...batch)
    next.value = end + 1
  } catch {
    if (request === controller) error.value = '正文读取失败'
  } finally {
    if (request === controller) busy.value = false
  }
}

function select(id: string) {
  navigation++
  pendingMatch.value = undefined
  matchKey.value = ''
  const item = book.value.find(node => node.id === id) ?? book.value.find(node => node.path.some(parent => parent.id === id))
  if (!item) return
  selected.value = item.id
  if (Number(route.query.id) === props.pdfId) {
    void router.replace({ query: { ...route.query, reading: 'structured', entry: item.id } })
  }
}

watch([() => route.query.entry, () => route.query.id, () => props.active, book], ([entry, id, active], previousRoute) => {
  if (!active || !book.value.length) return
  if (Number(id) === props.pdfId && typeof entry === 'string' && book.value.some(item => item.id === entry)) {
    if (selected.value !== entry) {
      navigation++
      pendingMatch.value = undefined
      selected.value = entry
    }
  } else if (!selected.value || (Number(id) === props.pdfId && previousRoute?.[1] !== id)) {
    selected.value = (book.value.find(item => item.level === 0 && /^第\s*\d+\s*章/.test(item.title)) ?? book.value[0])!.id
  }
}, { immediate: true })

watch([current, () => props.active, () => props.revision], ([item, active]) => {
  controller?.abort()
  controller = new AbortController()
  pages.value = []
  busy.value = false
  error.value = ''
  activeHeading.value = ''
  matchKey.value = ''
  figures.value = false
  openFigures.value = {}
  next.value = item?.page ?? 1
  figurePage.value = next.value
  scroll.value?.scrollTo(0, 0)
  if (!active) return
  if (item) {
    emit('location', item.page)
    void loadMore()
  }
}, { immediate: true })

function blockElement(key: string) {
  return Array.from(scroll.value?.querySelectorAll<HTMLElement>('[data-reading-block]') ?? [])
    .find(element => element.dataset.readingBlock === key)
}

function jumpToHeading(id: string) {
  blockElement(id)?.scrollIntoView({ block: 'start' })
  activeHeading.value = id
}

function updateActiveHeading() {
  if (!scroll.value) return
  const threshold = scroll.value.getBoundingClientRect().top + 40
  let visibleHeading = ''
  for (const element of scroll.value.querySelectorAll<HTMLElement>('h2[data-reading-block]')) {
    if (element.getBoundingClientRect().top > threshold) break
    visibleHeading = element.dataset.readingBlock ?? ''
  }
  activeHeading.value = visibleHeading
}

function navigate(page: number) {
  const item = [...book.value].reverse().find(entry => entry.page <= page)
  if (item) select(item.id)
}

const normalize = (text: string) => text.toLowerCase().replace(/\s+/g, '')
async function navigateMatch(hit: { page: number; occurrence: number; query: string; block?: number }) {
  const version = ++navigation
  let page: PdfReadingPage | undefined
  try {
    page = (await readPages(hit.page, hit.page))[0]
  } catch {
    // The section loader owns the retry and error state.
  }
  if (version !== navigation || !props.active) return
  const term = normalize(hit.query)
  let occurrence = hit.occurrence
  const indexed = hit.block === undefined ? undefined : page?.blocks[hit.block]
  const block = indexed && normalize(indexed.text).includes(term) ? indexed : page?.blocks.find(item => {
    if (!term) return false
    occurrence -= normalize(item.text).split(term).length - 1
    return occurrence < 0
  })
  const candidates = book.value.filter(item => item.page <= hit.page && hit.page <= item.end)
  const heading = block && candidates.find(item => item.page === hit.page && normalize(item.title) === normalize(block.text))
  const owner = heading || (page && block ? candidates.find(item => structuredPages([page], item)[0]?.blocks.some(candidate => candidate.id === block.id)) : undefined)
  const target = owner ?? candidates[candidates.length - 1]
  if (!target) return
  select(target.id)
  const selectedVersion = navigation
  await nextTick()
  // An unusually long section may put the hit beyond the first reading batch.
  if (selectedVersion !== navigation || !props.active) return
  if (hit.page >= next.value && hit.page >= target.page + 24 && page && current.value?.id === target.id) {
    controller?.abort()
    controller = new AbortController()
    busy.value = false
    pages.value = [page]
    next.value = hit.page + 1
  }
  if (!heading) pendingMatch.value = { page: hit.page, blockId: block?.id }
}

watch([flow, pendingMatch], ([items, match]) => {
  if (!match || !pages.value.some(page => page.page === match.page)) return
  const item = items.find(item => item.sources.some(source => source.page === match.page && source.block.id === match.blockId))
  pendingMatch.value = undefined
  if (item) {
    matchKey.value = item.key
    const element = blockElement(item.key)
    const figure = element?.closest<HTMLDetailsElement>('details')
    if (figure && element?.tagName !== 'SUMMARY') figure.open = true
    element?.scrollIntoView({ block: 'center' })
  } else {
    scroll.value?.querySelector(`[data-source-page="${match.page}"]`)?.scrollIntoView({ block: 'start' })
  }
}, { flush: 'post' })

defineExpose({ selected, headings, activeHeading, select, navigate, navigateMatch, jumpToHeading })
onBeforeUnmount(() => { navigation++; controller?.abort() })
</script>

<template>
  <div ref="scroll" class="structured-reader" @scroll.passive="updateActiveHeading">
    <article v-if="current" :key="current.id" class="structured-article">
      <nav v-if="current.path.length > 1" class="breadcrumb" aria-label="当前位置">
        <template v-for="item in current.path.slice(0, -1)" :key="item.id">
          <button type="button" @click="select(item.id)">{{ item.title }}</button><span aria-hidden="true">/</span>
        </template>
      </nav>
      <header>
        <h1>{{ current.title }}</h1>
        <button class="source" type="button" @click="emit('source', current.page)">查看 PDF 第 {{ current.page }} 页 ↗</button>
      </header>
      <p v-if="busy && !pages.length" role="status">正在读取正文…</p>
      <template v-for="group in groups" :key="group.kind === 'text' ? group.item.key : group.caption.key">
        <template v-if="group.kind === 'text'">
          <p v-if="!group.item.block" :data-source-page="group.item.page">第 {{ group.item.page }} 页暂无文字 <button @click="emit('source', group.item.page)">查看原页</button></p>
          <component v-else :is="group.item.block.kind === 'heading' ? 'h2' : 'p'"
            :data-source-page="group.item.page" :data-reading-block="group.item.key"
            :class="{ 'search-match': group.item.key === matchKey }"
            :style="{ textIndent: group.item.block.kind === 'paragraph' ? `${group.item.block.indent_em || 0}em` : undefined }">
            {{ group.item.block.text }}
          </component>
        </template>
        <details v-else class="reading-figure" @toggle="openFigures[group.caption.key] = ($event.target as HTMLDetailsElement).open">
          <summary :data-source-page="group.caption.page" :data-reading-block="group.caption.key" :class="{ 'search-match': group.caption.key === matchKey }">
            {{ group.caption.block?.text }}
          </summary>
          <PdfPagePreview v-if="openFigures[group.caption.key]" :pdf-id="pdfId" :page="group.caption.page" :revision="revision"
            :width="Math.max(100, Math.min((scroll?.clientWidth ?? 700) - 90, 680))" :height="1000" zoom="page-width" />
          <div v-if="group.fragments.length" class="figure-text" aria-label="图中文字">
            <p v-for="fragment in group.fragments" :key="fragment.key" :data-reading-block="fragment.key"
              :class="{ 'search-match': fragment.key === matchKey }">{{ fragment.block?.text }}</p>
          </div>
        </details>
      </template>
      <p v-if="error" role="alert">{{ error }} <button @click="loadMore">重试</button></p>
      <button v-else-if="next <= current.end && pages.length" :disabled="busy" @click="loadMore">{{ busy ? '读取中…' : '继续阅读本节' }}</button>
      <details class="figure-panel" @toggle="figures = ($event.target as HTMLDetailsElement).open">
        <summary>查看原页与图例</summary>
        <template v-if="figures">
          <div class="figure-controls">
            <button :disabled="figurePage <= current.page" @click="figurePage--">上一页</button>
            <span>第 {{ figurePage }} 页</span>
            <button :disabled="figurePage >= current.end" @click="figurePage++">下一页</button>
          </div>
          <PdfPagePreview :pdf-id="pdfId" :page="figurePage" :revision="revision"
            :width="Math.max(100, Math.min((scroll?.clientWidth ?? 700) - 40, 720))" :height="1000" zoom="page-width" />
        </template>
      </details>
      <footer class="section-navigation">
        <button v-if="previous" @click="select(previous.id)">← {{ previous.title }}</button>
        <button v-if="following" @click="select(following.id)">{{ following.title }} →</button>
      </footer>
    </article>
    <p v-else class="empty-reader">暂无可阅读的目录条目</p>
  </div>
</template>

<style scoped>
.structured-reader { flex: 1; min-width: 0; min-height: 0; overflow: auto; background: var(--reader-content); color: var(--reader-text); overscroll-behavior: contain; }
.structured-article { box-sizing: border-box; max-width: 820px; margin: 0 auto; padding: 24px clamp(16px, 4vw, 44px) 40px; font-size: 16px; line-height: 1.85; overflow-wrap: anywhere; }
.structured-article header { margin: 0 0 22px; }
.structured-article h1 { margin: 4px 0 6px; font-size: clamp(22px, 3vw, 30px); line-height: 1.45; }
.structured-article h2 { margin: 1.35em 0 .4em; font-size: 1.18em; }
.structured-article p { margin: 0 0 .85em; }
[data-reading-block] { scroll-margin: 16px; }
.search-match { background: var(--reader-active, #fff1c2); outline: 3px solid var(--reader-link, #b88d32); outline-offset: 4px; border-radius: 2px; }
.breadcrumb, .figure-controls, .section-navigation { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 12px; }
.breadcrumb, .source, .figure-controls { font-size: 13px; color: var(--reader-muted); }
button { border: 0; padding: 0; background: transparent; color: var(--reader-link); text-align: left; font: inherit; cursor: pointer; }
button:disabled { opacity: .45; cursor: default; }
.figure-panel, .section-navigation { margin-top: 18px; padding-top: 12px; border-top: 1px solid var(--reader-border); }
.figure-panel summary { font-size: 13px; cursor: pointer; }
.figure-controls { margin: 10px 0; }
.reading-figure { margin: 0 0 16px; border: 1px solid var(--reader-border); border-radius: 5px; padding: 6px 10px; overflow: auto; }
.reading-figure summary { cursor: pointer; color: var(--reader-link); font-size: 13px; }
.figure-text { margin: 8px 0; color: var(--reader-muted); font-size: 13px; }
.figure-text p { margin: 0; }
.empty-reader { padding: 16px; color: var(--reader-muted); }
</style>
