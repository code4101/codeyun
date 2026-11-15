<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { errorMessage, http } from '@/research/api/http'

interface AuthorPaper {
  paper_id: string
  title: string
  role: string
  role_label: string
  author_order?: number | null
  name_as_published: string
  affiliation_as_published?: string | null
}
interface AuthorEvidence {
  source_type: string
  title: string
  url: string
  quote: string
  checked_at: string
}
interface Author {
  id: string
  canonical_name_en: string
  canonical_name_zh?: string | null
  aliases: string[]
  pinyin_variants: string[]
  external_ids: Record<string, string>
  homepage?: string | null
  affiliations: string[]
  identity_confidence: string
  zh_name_status: 'verified' | 'not_found' | string
  notes: string
  verified_at: string
  papers?: AuthorPaper[]
  evidence?: AuthorEvidence[]
}

const route = useRoute()
const router = useRouter()
const query = ref(String(route.query.q || ''))
const status = ref<'all' | 'verified' | 'pending'>('all')
const items = ref<Author[]>([])
const detail = ref<Author | null>(null)
const listError = ref('')
const detailError = ref('')
const loading = ref(false)
const detailLoading = ref(false)
let listRequest = 0

const filtered = computed(() => items.value.filter(author => {
  if (status.value === 'verified') return author.zh_name_status === 'verified'
  if (status.value === 'pending') return author.zh_name_status !== 'verified'
  return true
}))
const selectedId = computed(() => String(route.params.author || ''))
const verifiedCount = computed(() => items.value.filter(author => author.zh_name_status === 'verified').length)

async function loadAuthors() {
  const request = ++listRequest
  loading.value = true
  listError.value = ''
  try {
    const q = String(route.query.q || '').trim()
    const collected: Author[] = []
    let total = 0
    do {
      const response = await http.get<{ items: Author[]; total?: number }>('/paper-research/authors', {
        params: { q, limit: 200, offset: collected.length },
        timeout: 20_000,
      })
      if (request !== listRequest) return
      const page = response.data
      collected.push(...page.items)
      total = page.total ?? collected.length
      if (!page.items.length) break
    } while (collected.length < total)
    items.value = collected
    const candidates = status.value === 'verified'
      ? items.value.filter(author => author.zh_name_status === 'verified')
      : items.value.filter(author => author.zh_name_status !== 'verified')
    const keepCurrent = items.value.some(author => author.id === selectedId.value)
    if (!keepCurrent && candidates[0]) {
      await router.replace({ path: `/paper-research/authors/${candidates[0].id}`, query: route.query })
    }
  } catch (error) {
    if (request === listRequest) listError.value = errorMessage(error)
  } finally {
    if (request === listRequest) loading.value = false
  }
}

async function loadDetail(id: string) {
  detail.value = null
  detailError.value = ''
  if (!id) return
  detailLoading.value = true
  try {
    detail.value = (await http.get<Author>(`/paper-research/authors/${encodeURIComponent(id)}`, { timeout: 20_000 })).data
  } catch (error) {
    detailError.value = errorMessage(error)
  } finally {
    detailLoading.value = false
  }
}

function submitSearch() {
  router.replace({ path: '/paper-research/authors', query: { ...route.query, q: query.value.trim() || undefined } })
}

function setStatus(value: 'all' | 'verified' | 'pending') {
  status.value = value
  const first = value === 'all'
    ? items.value[0]
    : items.value.find(author => value === 'verified' ? author.zh_name_status === 'verified' : author.zh_name_status !== 'verified')
  if (first) void router.push({ path: `/paper-research/authors/${first.id}`, query: route.query })
}

watch(() => route.query.q, value => {
  query.value = String(value || '')
  void loadAuthors()
})
watch(() => route.params.author, value => void loadDetail(String(value || '')), { immediate: true })
onMounted(loadAuthors)
</script>

<template>
  <section class="authors">
    <header class="hero">
      <div>
        <p class="eyebrow">Paper Research · Author Registry</p>
        <h1>作者库</h1>
        <p class="intro">按中英文名、拼音、机构与论文检索。相同拼音只作为线索；展示中文名前会核对主页、机构、论文、合作者或外部 ID。</p>
      </div>
      <RouterLink class="back" to="/paper-research/papers">论文库</RouterLink>
    </header>

    <div class="workspace">
      <aside class="directory">
        <form class="search" @submit.prevent="submitSearch">
          <input v-model="query" type="search" aria-label="搜索作者" placeholder="姓名、拼音、机构或论文…" />
          <button type="submit">搜索</button>
        </form>
        <div class="filters" role="tablist" aria-label="中文名核验状态">
          <button :aria-selected="status === 'all'" @click="setStatus('all')">全部 {{ items.length }}</button>
          <button :aria-selected="status === 'verified'" @click="setStatus('verified')">已核实中文名 {{ verifiedCount }}</button>
          <button :aria-selected="status === 'pending'" @click="setStatus('pending')">待补中文名 {{ items.length - verifiedCount }}</button>
        </div>
        <p v-if="listError" class="error" role="alert">{{ listError }}</p>
        <p v-else-if="loading" class="muted" role="status">正在检索作者库…</p>
        <ul v-else class="results">
          <li v-for="author in filtered" :key="author.id">
            <RouterLink :class="{ active: author.id === selectedId }" :to="{ path: `/paper-research/authors/${author.id}`, query: route.query }">
              <span class="identity">
                <strong>{{ author.canonical_name_zh || author.canonical_name_en }}</strong>
                <small v-if="author.canonical_name_zh">{{ author.canonical_name_en }}</small>
              </span>
              <span class="status" :class="{ verified: author.zh_name_status === 'verified' }">{{ author.zh_name_status === 'verified' ? '已核实' : '待核验中文名' }}</span>
              <span class="line">{{ author.affiliations.join(' · ') || '机构待补' }}</span>
              <span v-if="author.papers?.length" class="line papers">{{ author.papers.map(paper => paper.title).join(' / ') }}</span>
            </RouterLink>
          </li>
          <li v-if="!filtered.length" class="empty">没有匹配的作者。</li>
        </ul>
      </aside>

      <article class="profile">
        <p v-if="detailError" class="error" role="alert">{{ detailError }}</p>
        <p v-else-if="detailLoading" class="muted" role="status">正在读取作者详情…</p>
        <template v-else-if="detail">
          <div class="profile-head">
            <div>
              <p class="eyebrow">Verified researcher identity</p>
              <h2>{{ detail.canonical_name_zh || detail.canonical_name_en }}</h2>
              <p v-if="detail.canonical_name_zh" class="latin">{{ detail.canonical_name_en }}</p>
            </div>
            <a v-if="detail.homepage" class="homepage" :href="detail.homepage" target="_blank" rel="noopener">个人主页 ↗</a>
          </div>

          <dl class="facts">
            <div><dt>中文名状态</dt><dd>{{ detail.zh_name_status === 'verified' ? '已找到并核实' : '暂未找到可靠汉字署名' }}</dd></div>
            <div><dt>身份可信度</dt><dd>{{ detail.identity_confidence }}</dd></div>
            <div><dt>论文署名机构</dt><dd>{{ [...new Set((detail.papers || []).map(paper => paper.affiliation_as_published).filter(Boolean))].join(' · ') || detail.affiliations.join(' · ') || '待补' }}</dd></div>
            <div><dt>核验日期</dt><dd>{{ detail.verified_at }}</dd></div>
          </dl>

          <section>
            <h3>论文与角色</h3>
            <ul class="paper-list">
              <li v-for="paper in detail.papers || []" :key="paper.paper_id">
                <RouterLink :to="`/paper-research/papers/${paper.paper_id}`">{{ paper.title }}</RouterLink>
                <span>{{ paper.role_label }}<template v-if="paper.author_order"> · 第 {{ paper.author_order }} 署名</template></span>
                <small>{{ paper.name_as_published }}<template v-if="paper.affiliation_as_published"> · {{ paper.affiliation_as_published }}</template></small>
              </li>
              <li v-if="!detail.papers?.length" class="muted">此作者按论文族规则关联，尚未建立单篇署名记录。</li>
            </ul>
          </section>

          <section v-if="detail.affiliations.length">
            <h3>机构轨迹</h3>
            <p class="chips"><span v-for="affiliation in detail.affiliations" :key="affiliation">{{ affiliation }}</span></p>
          </section>

          <section v-if="detail.aliases.length || detail.pinyin_variants.length">
            <h3>别名与拼音</h3>
            <p class="aliases">{{ [...detail.aliases, ...detail.pinyin_variants].join(' · ') }}</p>
            <small>这些字段只参与召回，不能单独确认身份。</small>
          </section>

          <section>
            <h3>核验依据</h3>
            <ol class="evidence">
              <li v-for="source in detail.evidence || []" :key="source.source_type + source.url + source.quote">
                <a :href="source.url" target="_blank" rel="noopener">{{ source.title }}</a>
                <p>{{ source.quote }}</p>
                <small>{{ source.source_type }} · {{ source.checked_at }}</small>
              </li>
            </ol>
          </section>

          <section v-if="detail.notes">
            <h3>匹配备注</h3>
            <p class="notes">{{ detail.notes }}</p>
          </section>
        </template>
        <div v-else class="placeholder"><p>选择一位作者查看身份、论文角色与核验依据。</p></div>
      </article>
    </div>
  </section>
</template>

<style scoped>
.authors { box-sizing: border-box; height: 100%; min-height: 0; display: flex; flex-direction: column; color: var(--el-text-color-primary); }
.hero { flex: 0 0 auto; display: flex; align-items: flex-start; justify-content: space-between; gap: 24px; padding: 4px 0 16px; border-bottom: 1px solid var(--el-border-color-lighter); }
.eyebrow { margin: 0 0 4px; color: var(--el-text-color-secondary); font-size: 11px; font-weight: 650; letter-spacing: .08em; text-transform: uppercase; }
h1 { margin: 0; font-size: 22px; line-height: 1.25; }
.intro { max-width: 760px; margin: 7px 0 0; color: var(--el-text-color-secondary); font-size: 13px; line-height: 1.65; }
.back, .homepage { color: #2563eb; text-decoration: none; white-space: nowrap; }
.back { padding: 5px 10px; border: 1px solid var(--el-border-color); border-radius: 5px; }
.workspace { flex: 1 1 0; min-height: 0; display: grid; grid-template-columns: minmax(270px, .8fr) minmax(430px, 1.5fr); gap: 18px; padding-top: 16px; }
.directory, .profile { min-height: 0; overflow: auto; overscroll-behavior: contain; scrollbar-gutter: stable; }
.directory { padding-right: 4px; }
.search { display: flex; gap: 8px; }
input, button { box-sizing: border-box; font: inherit; color: inherit; }
input { min-width: 0; flex: 1; padding: 9px 11px; border: 1px solid var(--el-border-color); border-radius: 6px; background: var(--el-bg-color); }
button { cursor: pointer; padding: 6px 10px; border: 1px solid var(--el-border-color); border-radius: 5px; background: var(--el-bg-color); }
.filters { display: flex; gap: 4px; margin: 10px 0; overflow-x: auto; }
.filters button { border: 0; border-bottom: 2px solid transparent; border-radius: 0; padding: 7px 8px 8px; white-space: nowrap; background: transparent; color: var(--el-text-color-secondary); font-size: 12px; }
.filters button[aria-selected='true'] { border-bottom-color: currentColor; color: var(--el-text-color-primary); font-weight: 650; }
.results { margin: 0; padding: 0; list-style: none; display: grid; gap: 6px; }
.results > li:not(.empty) > a { display: grid; grid-template-columns: minmax(0, 1fr) max-content; gap: 3px 10px; padding: 10px 11px; border: 1px solid transparent; border-radius: 7px; color: inherit; text-decoration: none; background: color-mix(in srgb, var(--el-fill-color-light) 72%, transparent); }
.results > li > a:hover, .results > li > a.active { border-color: color-mix(in srgb, #2563eb 30%, var(--el-border-color)); background: color-mix(in srgb, #2563eb 7%, var(--el-bg-color)); }
.identity { min-width: 0; display: flex; align-items: baseline; gap: 8px; }
.identity strong, .identity small, .line { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.identity strong { font-size: 14px; font-weight: 600; }
.identity small { color: var(--el-text-color-secondary); font-size: 12px; }
.status { color: var(--el-text-color-secondary); font-size: 11px; }
.status.verified { color: #15803d; }
.line { grid-column: 1 / -1; color: var(--el-text-color-secondary); font-size: 12px; }
.line.papers { color: var(--el-text-color-regular); }
.empty { padding: 20px 8px; color: var(--el-text-color-secondary); }
.profile { padding: 2px 8px 28px; }
.profile-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; }
h2 { margin: 0; font-size: 25px; line-height: 1.25; }
.latin { margin: 2px 0 0; color: var(--el-text-color-secondary); font-size: 15px; }
.homepage { font-size: 13px; }
.facts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1px; margin: 22px 0; border: 1px solid var(--el-border-color-lighter); border-radius: 7px; overflow: hidden; background: var(--el-border-color-lighter); }
.facts div { padding: 11px 13px; background: var(--el-bg-color); }
dt { margin-bottom: 4px; color: var(--el-text-color-secondary); font-size: 11px; }
dd { margin: 0; font-size: 13px; line-height: 1.5; }
section { margin-top: 24px; }
h3 { margin: 0 0 10px; font-size: 14px; }
.paper-list, .evidence { margin: 0; padding-left: 20px; }
.paper-list li, .evidence li { margin: 0 0 10px; padding-left: 2px; }
.paper-list a, .evidence a { color: #2563eb; text-decoration: none; }
.paper-list a:hover, .evidence a:hover { text-decoration: underline; }
.paper-list span { margin-left: 10px; color: var(--el-text-color-secondary); font-size: 12px; }
.paper-list small { display: block; margin-top: 2px; color: var(--el-text-color-secondary); }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; }
.chips span { padding: 3px 8px; border-radius: 999px; background: var(--el-fill-color-light); font-size: 12px; }
.aliases, .notes { margin: 0 0 5px; color: var(--el-text-color-regular); line-height: 1.7; }
.evidence p { margin: 3px 0; color: var(--el-text-color-regular); font-size: 13px; line-height: 1.6; }
.evidence small { color: var(--el-text-color-secondary); }
.muted, .placeholder { color: var(--el-text-color-secondary); }
.muted { padding: 8px 0; }
.error { color: #b91c1c; }
@media (max-width: 820px) {
  .authors { height: auto; min-height: 100%; }
  .workspace { grid-template-columns: minmax(0, 1fr); overflow: visible; }
  .directory, .profile { overflow: visible; }
  .facts { grid-template-columns: minmax(0, 1fr); }
}
</style>
