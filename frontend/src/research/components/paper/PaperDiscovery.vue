<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { http, errorMessage } from '@/research/api/http'
import SheetGrid from '@/research/components/sheet/SheetGrid.vue'

interface Paper { id: string; title: string; title_zh: string; abstract: string; abstract_zh: string; topic: string; collection: string; collection_name: string; mine: boolean; href: string; has_pdf: boolean; has_html: boolean; cited_by: { id: string; title: string }[]; meta?: { authors?: string[]; published?: string; venue?: {name: string} } }
const route = useRoute()
const items = ref<Paper[]>([]), error = ref(''), loading = ref(true)
const group = ref('mine'), query = ref(''), collection = ref(String(route.query.c || '')), view = ref('list')
const pending = ref('')
const root = ref<HTMLElement>()
const page = ref(1)
const counts = ref({ mine: 0, references: 0 })
const loaded = new Set<string>()
const collections = computed(() => [...new Map(items.value.filter(p => p.collection !== 'references').map(p => [p.collection, p.collection_name])).entries()])
const filtered = computed(() => items.value.filter(p => p.mine === (group.value === 'mine'))
  .filter(p => !collection.value || p.collection === collection.value)
  .filter(p => !query.value.trim() || [p.title, p.title_zh, p.topic, ...(p.meta?.authors || [])].join(' ').toLowerCase().includes(query.value.trim().toLowerCase())))
const rows = computed(() => filtered.value.map(p => ({论文: `[${p.title_zh || p.title}](${p.href})`, 方向: p.topic || '', 发表于: p.meta?.venue?.name || '', 年份: p.meta?.published || '', 摘要: p.abstract_zh || p.abstract || ''})))
const visible = computed(() => filtered.value.slice((page.value - 1) * 30, page.value * 30))
watch([group, query, collection], () => { page.value = 1 })
watch([page, group, query, collection], () => { root.value?.closest('.papers')?.scrollTo({ top: 0 }) })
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
onMounted(() => loadGroup(group.value))

</script>
<template>
  <section ref="root" class="discovery">
    <header><h1>论文库</h1><div class="groups" role="tablist" aria-label="论文分组">
      <button role="tab" :aria-selected="group === 'mine'" @click="changeGroup('mine')">我的论文 <small>{{ loaded.size ? counts.mine : '—' }}</small></button>
      <button role="tab" :aria-selected="group === 'references'" @click="changeGroup('references')">引用文献 <small>{{ loaded.size ? counts.references : '—' }}</small></button>
    </div></header>
    <div class="tools">
      <input v-model="query" type="search" aria-label="搜索论文" placeholder="搜索中文 / 英文标题、作者、研究方向…" />
      <select v-model="collection" aria-label="合集"><option value="">全部合集</option><option v-for="[id,name] in collections" :key="id" :value="id">{{ name }}</option></select>
      <select v-model="view" aria-label="显示方式"><option value="list">论文列表</option><option value="table">表格</option></select>
    </div>
    <p v-if="error" role="alert">{{ error }}</p><p v-if="loading" role="status">正在读取论文目录…</p>
    <template v-else>
      <p class="count">{{ filtered.length }} 篇 · {{ group === 'mine' ? '收藏与计划阅读' : '阅读中发现的文献，加入后可在我的论文中管理' }}</p>
      <SheetGrid v-if="view === 'table'" :model-value="rows" :columns="['论文','方向','发表于','年份']" :link-columns="{论文: ''}" read-only :min-rows="0" />
      <div v-else class="results">
        <article v-for="p in visible" :key="p.id">
          <div class="entry"><h2><RouterLink v-if="p.href.startsWith('/')" :to="p.href" :title="p.title">{{ p.title_zh || p.title }}</RouterLink><a v-else-if="p.href" :href="p.href" :title="p.title" target="_blank" rel="noopener">{{ p.title_zh || p.title }}</a><span v-else>{{ p.title_zh || p.title }}</span></h2>
          <button :disabled="pending === p.id" @click="toggle(p)">{{ p.mine ? '移至引用文献' : '加入我的论文' }}</button></div>
          <div class="meta"><span>{{ p.meta?.published?.slice(0,4) }}</span><span>{{ p.topic }}</span><span>{{ p.meta?.venue?.name }}</span><span>{{ p.has_html ? '中文阅读' : p.has_pdf ? 'PDF' : '文献线索' }}</span></div>
          <details v-if="p.cited_by.length"><summary>被 {{ p.cited_by.length }} 篇库内论文引用</summary><RouterLink v-for="from in p.cited_by" :key="from.id" :to="`/paper-research/papers/${from.id}`">{{ from.title }}</RouterLink></details>
        </article>
        <p v-if="!filtered.length">没有匹配的论文。</p>
        <div v-if="filtered.length > 30" class="tools"><button :disabled="page === 1" @click="page--">上一页</button><span>{{ page }} / {{ Math.ceil(filtered.length / 30) }}</span><button :disabled="page * 30 >= filtered.length" @click="page++">下一页</button></div>
      </div>
    </template>
  </section>
</template>
<style scoped>
.discovery{max-width:100%;min-width:0;color:var(--el-text-color-primary)}
header,.groups,.tools,.entry,.meta{display:flex;align-items:center;gap:16px;flex-wrap:wrap}header{margin-bottom:18px}h1{font-size:22px;margin:0}.groups{gap:4px}.groups button{border:0;border-bottom:2px solid transparent;border-radius:0;padding:10px 14px;background:transparent}.groups button[aria-selected=true]{border-color:currentColor;font-weight:600}small,.count,.original,.meta{color:var(--el-text-color-secondary)}
button,input,select{font:inherit;color:inherit}button,select{cursor:pointer}button{border:1px solid var(--el-border-color);background:var(--el-bg-color);border-radius:5px;padding:5px 10px}.tools{gap:10px}.tools input{width:min(520px,100%);box-sizing:border-box}.tools input,.tools select{border:1px solid var(--el-border-color);border-radius:6px;background:var(--el-bg-color);padding:9px 12px}.count{font-size:13px;margin:16px 0 0}.results{width:max-content;max-width:100%}.results article{padding:8px 0;border-bottom:1px solid var(--el-border-color-lighter)}h2{font-size:15px;line-height:1.6;margin:0;flex:0 1 auto;min-width:0;overflow-wrap:anywhere}h2 a{color:inherit;text-decoration:none}h2 a:hover{text-decoration:underline}.entry{gap:6px 12px}.entry button{font-size:12px;flex-shrink:0}.original{font-size:12px;margin:4px 0}.meta{font-size:12px;gap:12px;margin-top:4px}.abstract{font-size:14px;line-height:1.85;margin:9px 0 0;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}details{font-size:12px;margin-top:5px;color:var(--el-text-color-secondary)}details a{display:block;margin:5px 0;color:var(--el-color-primary)}
</style>
