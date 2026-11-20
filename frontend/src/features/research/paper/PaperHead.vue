<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import PaperBadges from './PaperBadges.vue'
import type { PaperMetrics } from './paperBadges'
import { paperAppearance } from './paperAppearance'
export interface PaperVenue { name: string; url?: string; source: string; workshop?: boolean }
/** venue：正式发表位置（fetch_papers.py 的 find_venue 查 OpenReview / Crossref / OpenAlex），null 表示截至 venue_checked 只有 arXiv 预印本。 */
/** people：作者、单位的中文名（paper_people.py），作者只收网上查到、拼音核对过的，没有就不显示。 */
export interface PaperAuthorLink { id?: string; zh?: string | null; url?: string | null; role?: string | null; checked?: string }
export interface PaperPeople { affiliations?: Record<string, string>; authors?: Record<string, PaperAuthorLink> }
export interface PaperMeta { arxiv: string; version: number; published: string; updated: string; title?: string; authors?: string[]; venue?: PaperVenue | null; venue_checked?: string; metrics?: PaperMetrics | null; people?: PaperPeople | null }
/** 论文标题下的元信息，按论文惯例：作者 → 单位 → arXiv 首发与版本时间 → 发表位置与引用量。 */
const props = defineProps<{
  meta?: PaperMeta | null
  affiliations?: string[]
  authorGroups?: string[]
  url?: string
  /** 跟随正文语言：中文用已核实译名，英文用原名；双语模式才同时展示。 */
  lang?: 'en' | 'zh' | 'both'
}>()
const metrics = computed(() => props.meta?.metrics)
const appearance = computed(() => paperAppearance(metrics.value, props.meta?.venue, props.meta?.published))
const zh = computed(() => props.lang !== 'en')
// 配对信息在两种语言下都保留；显示语言只决定哪一侧作为正文。
const people = computed(() => props.meta?.people || {})
// arXiv 有的把「DeepSeek-AI: 作者…」拆成了单独一个「:」作者，只有标点的去掉
const authors = computed(() => (props.meta?.authors ?? []).filter(en => /\w/.test(en)).map(en => ({ en, zh: people.value.authors?.[en] })))
const affs = computed(() => (props.affiliations ?? []).map(en => ({ en, zh: people.value.affiliations?.[en] })))
const counterpart = (en: string, translated?: string | null) => translated && translated !== en
  ? (zh.value ? en : translated) : undefined
</script>

<template>
  <div class="head">
    <p v-if="authorGroups?.length" class="author-groups">{{ authorGroups.join(' · ') }}</p>
    <p v-if="authors.length" class="authors">
      <template v-for="(a, i) in authors" :key="a.en">
        <template v-if="i">, </template>
        <component :is="a.zh?.id ? RouterLink : 'span'" :class="{ 'author-link': a.zh?.id }" :to="a.zh?.id ? `/paper-research/authors/${a.zh.id}` : undefined">
          <span :title="counterpart(a.en, a.zh?.zh)">{{ zh && a.zh?.zh ? a.zh.zh : a.en }}</span>
          <span v-if="lang === 'both' && a.zh?.zh && a.zh.zh !== a.en" class="en" :title="a.zh.zh"> {{ a.en }}</span>
        </component>
      </template>
    </p>
    <p v-if="affs.length" class="affs">
      <template v-for="(a, i) in affs" :key="a.en">
        <template v-if="i"> · </template>
        <span :title="counterpart(a.en, a.zh)">{{ zh && a.zh ? a.zh : a.en }}</span>
        <span v-if="lang === 'both' && a.zh && a.zh !== a.en" class="en" :title="a.zh"> {{ a.en }}</span>
      </template>
    </p>
    <p v-if="meta" class="pub">
      <a :href="url || `https://arxiv.org/abs/${meta.arxiv}`" target="_blank" rel="noopener">arXiv:{{ meta.arxiv }}</a>
      <span>{{ meta.published }} 首发<template v-if="meta.version > 1">，v{{ meta.version }} 更新于 {{ meta.updated }}</template></span>
    </p>
    <div class="publication">
      <a v-if="meta?.venue" class="venue" :style="appearance.style" :title="appearance.title" :href="meta.venue.url" target="_blank" rel="noopener">{{ meta.venue.name }}<span v-if="meta.venue.workshop && !/workshop/i.test(meta.venue.name)" class="tag">Workshop</span></a>
      <PaperBadges v-if="metrics" :metrics="metrics" :venue="meta?.venue" hide-venue-badges />
    </div>
    <p v-if="!meta?.venue && meta?.venue_checked" class="venue none">未查到正式发表，目前是 arXiv 预印本（{{ meta.venue_checked }} 查）</p>
  </div>
</template>

<style scoped>
.head { margin: 6px 0 0; font-size: 13.5px; line-height: 1.6; }
.head p { margin: 0 0 2px; }
.authors { color: #1f2937; }
.authors .en { color: #6b7280; font-size: 12.5px; }.authors .author-link { color: inherit; text-decoration: none; }.authors .author-link:hover { text-decoration: underline; }
.affs { color: #6b7280; }
.pub { display: flex; flex-wrap: wrap; gap: 0 12px; color: #6b7280; }
.pub a { color: #2563eb; }
.venue { color: #374151; font-weight: 500; }
.publication { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; }
/* 颜色由共享的 CCF 会议／期刊映射计算；未知发表保持中性灰。 */
.head .publication a.venue { text-decoration: none; }
a.venue:hover { text-decoration: underline; }
.publication :deep(.pb-badges) { margin: 0; }
.venue .tag { margin-left: 6px; padding: 0 5px; border: 1px solid #d1d5db; border-radius: 3px; font-size: 11.5px; font-weight: 400; color: #6b7280; }
.venue.none { color: #9ca3af; font-weight: 400; }
</style>

