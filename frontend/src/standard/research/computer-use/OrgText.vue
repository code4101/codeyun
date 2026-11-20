<script setup lang="ts">
import { computed } from 'vue'

/** 机构名带悬停解释（表在 backend/.../data/computer_use_orgs.json）：文中认出的机构名加虚线，悬停浮出一句话介绍，点击打开官网。 */
export interface Org { names: string[]; desc: string; url?: string }
const props = defineProps<{ text: string; orgs?: Org[] }>()

const parts = computed(() => {
  const by = new Map<string, Org>()
  for (const o of props.orgs ?? []) for (const n of o.names) by.set(n, o)
  if (!by.size) return [{ t: props.text }]
  // 长名字先匹配（「阿里巴巴通义实验室」优先于「通义」），英文名按词边界
  const names = [...by.keys()].sort((a, b) => b.length - a.length).map(n => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const re = new RegExp(names.map(n => /^\w/.test(n) ? `(?<![\\w-])${n}(?![\\w-])` : n).join('|'), 'g')
  const out: { t: string; org?: Org }[] = []
  let i = 0
  for (const m of props.text.matchAll(re)) {
    if (m.index! > i) out.push({ t: props.text.slice(i, m.index) })
    out.push({ t: m[0], org: by.get(m[0]) })
    i = m.index! + m[0].length
  }
  if (i < props.text.length) out.push({ t: props.text.slice(i) })
  return out
})
</script>

<template>
  <span class="org-text"><template v-for="(p, k) in parts" :key="k"><span v-if="p.org" class="org"><a :href="p.org.url" target="_blank" rel="noopener">{{ p.t }}</a><span class="card">{{ p.org.desc }}</span></span><template v-else>{{ p.t }}</template></template></span>
</template>

<style scoped>
.org { position: relative; }
.org a { color: inherit; text-decoration: underline dotted #9ca3af; text-underline-offset: 3px; cursor: help; }
.org a[href] { cursor: pointer; }
.card { position: absolute; left: 0; top: calc(100% + 6px); z-index: 30; width: max-content; max-width: 320px; padding: 8px 10px; border: 1px solid #e5e7eb; border-radius: 6px;
  background: #fff; box-shadow: 0 4px 14px rgb(0 0 0 / 10%); color: #374151; font-size: 13px; font-weight: 400; line-height: 1.55; white-space: normal;
  visibility: hidden; opacity: 0; transition: opacity .12s; pointer-events: none; }
.org:hover .card { visibility: visible; opacity: 1; }
</style>
