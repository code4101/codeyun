<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { http, errorMessage } from '@/research/api/http'
import SheetGrid from '@/research/components/sheet/SheetGrid.vue'
import { paperAppearance } from './paperAppearance'

interface Paper { id: string; title: string; title_zh: string; abstract: string; abstract_zh: string; topic: string; collection: string; collection_name: string; mine: boolean; href: string; has_pdf: boolean; has_html: boolean; cited_by: { id: string; title: string }[]; meta?: { authors?: string[]; people?: { authors?: Record<string, { zh?: string | null }> }; published?: string; venue?: {name: string} } }
const route = useRoute()
const items = ref<Paper[]>([]), error = ref(''), loading = ref(true)
const group = ref('mine'), query = ref(''), collection = ref(String(route.query.c || '')), view = ref('list')
const pending = ref('')
const root = ref<HTMLElement>()
const resultViewport = ref<HTMLElement>()
const page = ref(1)
const pageSize = ref(10)
const rowHeight = ref(35)
const counts = ref({ mine: 0, references: 0 })
const loaded = new Set<string>()
let resizeObserver: ResizeObserver | null = null
let measureFrame = 0
const collections = computed(() => [...new Map(items.value.filter(p => p.collection !== 'references').map(p => [p.collection, p.collection_name])).entries()])
const filtered = computed(() => items.value.filter(p => p.mine === (group.value === 'mine'))
  .filter(p => !collection.value || p.collection === collection.value)
  .filter(p => !query.value.trim() || [p.title, p.title_zh, p.topic, ...(p.meta?.authors || []), ...Object.values(p.meta?.people?.authors || {}).map(a => a.zh || '')].join(' ').toLowerCase().includes(query.value.trim().toLowerCase()))
  .sort((a, b) => (Number.parseInt(b.meta?.published?.slice(0, 4) || '') || 0) - (Number.parseInt(a.meta?.published?.slice(0, 4) || '') || 0)))
const rows = computed(() => filtered.value.map(p => ({论文: `[${p.title_zh || p.title}](${p.href})`, 方向: p.topic || '', 发表于: p.meta?.venue?.name || '', 年份: p.meta?.published || '', 摘要: p.abstract_zh || p.abstract || ''})))
const pageCount = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize.value)))
const visible = computed(() => filtered.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const appearances = computed(() => new Map(visible.value.map(p => [p.id, paperAppearance(undefined, p.meta?.venue, p.meta?.published)])))
const minimumResultsHeight = computed(() => `${rowHeight.value * Math.min(10, filtered.value.length) + (filtered.value.length ? 12 : 0)}px`)
watch([group, query, collection], () => { page.value = 1; scheduleMeasure() })
watch([page, group, query, collection], () => { root.value?.closest<HTMLElement>('.papers')?.scrollTo({ top: 0 }) })
watch(pageCount, value => { if (page.value > value) page.value = value; scheduleMeasure() }, { flush: 'post' })
watch([loading, view, filtered], scheduleMeasure, { flush: 'post' })

/** 先让列表拿到布局宽度，再用剩余高度和实际行高确定本页条数；只响应尺寸和内容变化，不做定时轮询。 */
function scheduleMeasure() {
  if (typeof window === 'undefined') return
  cancelAnimationFrame(measureFrame)
  measureFrame = requestAnimationFrame(() => { void nextTick(measurePageSize) })
}
function measurePageSize() {
  const viewport = resultViewport.value
  if (!viewport || loading.value || view.value !== 'list' || !filtered.value.length) return
  const article = viewport.querySelector<HTMLElement>('.results article')
  const results = viewport.querySelector<HTMLElement>('.results')
  const measuredRowHeight = article?.getBoundingClientRect().height ?? 0
  if (!results || measuredRowHeight <= 0) return
  const style = getComputedStyle(results)
  const pixels = (value: string) => Number.parseFloat(value) || 0
  const resultInset = pixels(style.marginTop) + pixels(style.marginBottom) + pixels(style.paddingTop) + pixels(style.paddingBottom)
  const available = Math.max(0, viewport.clientHeight - resultInset - 1)
  const next = Math.max(10, Math.floor(available / measuredRowHeight))
  rowHeight.value = measuredRowHeight
  if (pageSize.value !== next) pageSize.value = next
  if (page.value > pageCount.value) page.value = pageCount.value
}
function observeLayout() {
  if (typeof ResizeObserver === 'undefined') return
  resizeObserver?.disconnect()
  const host = root.value?.closest('.papers')
  if (host) resizeObserver?.observe(host)
  if (resultViewport.value) resizeObserver?.observe(resultViewport.value)
}
async function toggle(p: Paper) {
  pending.value = p.id; error.value = ''
  try { await http.put(`/paper-research/discovery/${p.id}/membership`, { mine: !p.mine }); p.mine = !p.mine; counts.value.mine += p.mine ? 1 : -1; counts.value.references += p.mine ? -1 : 1 }
  catch(e) { error.value = errorMessage(e) }
  finally { pending.value = '' }
}
function changeGroup(value: string) { group.value = value; collection.value = '' }
async function loadGroup(value: string) {
  if (loaded.has(value)) return
  loading.value = true; error.value = ''
  try {
    const response = (await http.get('/paper-research/discovery', { params: { group: value } })).data
    const merged = new Map(items.value.map(p => [p.id, p]))
    for (const item of response.items) merged.set(item.id, item)
    items.value = [...merged.values()]
    counts.value = response.counts || { mine: response.items.filter((p: Paper) => p.mine).length, references: response.items.filter((p: Paper) => !p.mine).length }
    loaded.add(value)
  } catch(e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
watch(group, loadGroup)
onMounted(async () => {
  resizeObserver = new ResizeObserver(scheduleMeasure)
  observeLayout()
  await loadGroup(group.value)
  observeLayout()
  scheduleMeasure()
})
onBeforeUnmount(() => {
  cancelAnimationFrame(measureFrame)
  resizeObserver?.disconnect()
})
</script>
<template>
  <section ref="root" class="discovery">
    <header><h1>论文库</h1><div class="groups" role="tablist" aria-label="论文分组">
      <button role="tab" :aria-selected="group === 'mine'" @click="changeGroup('mine')">我的论文 <small>{{ loaded.size ? counts.mine : '—' }}</small></button>
      <button role="tab" :aria-selected="group === 'references'" @click="changeGroup('references')">引用文献 <small>{{ loaded.size ? counts.references : '—' }}</small></button>
    </div><RouterLink class="authors-link" to="/paper-research/authors">作者库 →</RouterLink></header>
    <div class="tools">
      <input v-model="query" type="search" aria-label="搜索论文" placeholder="搜索论文…" />
      <select v-model="collection" aria-label="合集"><option value="">全部合集</option><option v-for="[id,name] in collections" :key="id" :value="id">{{ name }}</option></select>
      <select v-model="view" aria-label="显示方式"><option value="list">论文列表</option><option value="table">表格</option></select>
    </div>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="loading" role="status">正在读取论文目录…</p>
    <template v-else>
      <p v-if="query || collection" class="count">{{ filtered.length }} 篇</p>
      <SheetGrid v-if="view === 'table'" :model-value="rows" :columns="['论文','方向','发表于','年份']" :link-columns="{论文: ''}" read-only :min-rows="0" />
      <div v-else ref="resultViewport" class="result-view" :class="{ empty: !filtered.length }" :style="{ minHeight: minimumResultsHeight }">
        <div class="results">
          <article v-for="p in visible" :key="p.id">
            <h2><RouterLink v-if="p.href.startsWith('/')" :to="p.href">{{ p.title_zh || p.title }}</RouterLink><a v-else-if="p.href" :href="p.href" target="_blank" rel="noopener">{{ p.title_zh || p.title }}</a><span v-else>{{ p.title_zh || p.title }}</span></h2>
            <span class="year">{{ p.meta?.published?.slice(0,4) }}</span>
            <span class="venue" :style="appearances.get(p.id)?.style" :title="appearances.get(p.id)?.title">{{ p.meta?.venue?.name }}</span>
            <div class="citations"><details v-if="p.cited_by.length"><summary>被引 {{ p.cited_by.length }}</summary><div class="sources"><RouterLink v-for="from in p.cited_by" :key="from.id" :to="`/paper-research/papers/${from.id}`">{{ from.title }}</RouterLink></div></details></div>
            <button class="membership" :aria-label="p.mine ? '移至引用文献' : '加入我的论文'" :disabled="pending === p.id" @click="toggle(p)">{{ p.mine ? '移出' : '加入' }}</button>
          </article>
          <p v-if="!filtered.length">没有匹配的论文。</p>
        </div>
      </div>
      <div v-if="view === 'list' && filtered.length > pageSize" class="pager"><button :disabled="page === 1" @click="page--">上一页</button><span>{{ page }} / {{ pageCount }}</span><button :disabled="page === pageCount" @click="page++">下一页</button></div>
    </template>
  </section>
</template>
<style scoped>
.discovery{container-type:inline-size;display:flex;flex-direction:column;height:100%;min-height:0;max-width:100%;min-width:0;color:var(--el-text-color-primary)}
header,.groups,.tools{display:flex;align-items:center;gap:16px;flex-wrap:wrap}header{justify-content:flex-start}.authors-link{margin-left:auto;color:var(--el-text-color-secondary);text-decoration:none;font-size:13px}.authors-link:hover{color:var(--el-text-color-primary)}header{flex:0 0 auto;margin-bottom:18px}h1{font-size:22px;margin:0}.groups{gap:4px}.groups button{border:0;border-bottom:2px solid transparent;border-radius:0;padding:10px 14px;background:transparent}.groups button[aria-selected=true]{border-color:currentColor;font-weight:600}small,.count,.original,.meta{color:var(--el-text-color-secondary)}
button,input,select{font:inherit;color:inherit}button,select{cursor:pointer}button{border:1px solid var(--el-border-color);background:var(--el-bg-color);border-radius:5px;padding:5px 10px}.tools{flex:0 0 auto;gap:10px}.tools input{width:min(520px,100%);box-sizing:border-box}.tools input,.tools select{border:1px solid var(--el-border-color);border-radius:6px;background:var(--el-bg-color);padding:9px 12px}.count{flex:0 0 auto;font-size:13px;margin:16px 0 0}.results{margin-top:12px;column-gap:12px}
.result-view{flex:1 1 0;min-width:0}.result-view.empty{flex-basis:auto}.pager{display:flex;flex:0 0 auto;align-items:center;gap:10px;margin-top:8px}.pager span{font-size:13px;color:var(--el-text-color-secondary)}
/* 普通 Grid 是兼容基线；不支持 subgrid 的浏览器仍按五列显示，不能退成逐项堆叠。 */
.results{display:block;width:100%;max-width:1000px}
.results article{display:grid;grid-template-columns:minmax(0,1fr) 4ch minmax(0,18ch) 6ch max-content;column-gap:12px;align-items:center;min-width:0;padding:5px 0;border-bottom:1px solid var(--el-border-color-lighter)}
@supports(grid-template-columns:subgrid){
  .results{display:grid;grid-template-columns:minmax(0,max-content) max-content minmax(0,max-content) max-content max-content;width:max-content;max-width:100%}
  .results article{grid-template-columns:subgrid;grid-column:1/-1}
}
@supports not (grid-template-columns:subgrid){
  @media(max-width:1000px){
    .results article{grid-template-columns:minmax(0,1fr) 4ch minmax(0,10ch) 6ch max-content;column-gap:8px}
  }
}
h2{font-size:14px;font-weight:500;line-height:24px;margin:0;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}h2 a{color:inherit;text-decoration:none}h2 a:hover{text-decoration:underline}
.year,.venue,.citations{font-size:12px;color:var(--el-text-color-secondary);white-space:nowrap}.venue{max-width:24ch;overflow:hidden;text-overflow:ellipsis}
.membership{font-size:12px;padding:2px 6px;white-space:nowrap}
details{position:relative}summary{cursor:pointer}.sources{position:absolute;right:0;top:100%;z-index:10;width:max-content;max-width:min(480px,80vw);padding:8px 12px;border:1px solid var(--el-border-color);border-radius:5px;background:var(--el-bg-color);box-shadow:var(--el-box-shadow-light);white-space:normal}.sources a{display:block;margin:4px 0;color:var(--el-text-color-primary);line-height:1.6}
.results>p{grid-column:1/-1}
@container(max-width:600px){.results{column-gap:8px}.venue{max-width:10ch}}
</style>


