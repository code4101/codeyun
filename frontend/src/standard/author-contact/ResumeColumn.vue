<script setup lang="ts">
import { ref } from 'vue'
import type { ResumeEntry } from './resume'
defineProps<{ entries: ResumeEntry[]; label: string; activeId: string }>()
const emit = defineEmits<{ select: [id: string] }>()
const scroller = ref<HTMLElement>()
// 本栏独立滚动，选择只反馈给本栏时间轴。
function updatePosition() {
  const root = scroller.value
  if (!root) return
  const top = root.getBoundingClientRect().top
  const current = Array.from(root.querySelectorAll<HTMLElement>('[data-entry]'))
    .find(card => card.getBoundingClientRect().bottom > top + 100)
  if (current?.dataset.entry) emit('select', current.dataset.entry)
}
function jumpTo(id: string) {
  const root = scroller.value
  const card = Array.from(root?.querySelectorAll<HTMLElement>('[data-entry]') ?? []).find(item => item.dataset.entry === id)
  if (!root || !card) return
  // 不使用 scrollIntoView，避免连带滚动页面或导航栏。
  root.scrollTo({ top: root.scrollTop + card.getBoundingClientRect().top - root.getBoundingClientRect().top, behavior: 'instant' })
  emit('select', id)
}
defineExpose({ jumpTo })
</script>
<template>
  <div ref="scroller" class="column-scroll" :aria-label="`${label}内容，可独立滚动`" tabindex="0" @scroll.passive="updatePosition">
    <article v-for="(entry, index) in entries" :key="entry.id" :data-entry="entry.id" class="entry" :class="{ 'is-current': entry.id === activeId }">
      <div class="entry-meta"><span>{{ entry.date }}</span><span class="entry-number">{{ String(index + 1).padStart(2, '0') }}</span></div>
      <h3>{{ entry.title }}</h3>
      <p class="entry-context">{{ entry.context }}</p>
      <p v-for="paragraph in entry.paragraphs" :key="paragraph" class="entry-text">{{ paragraph }}</p>
      <ul v-if="entry.highlights" class="entry-highlights"><li v-for="highlight in entry.highlights" :key="highlight">{{ highlight }}</li></ul>
      <div class="entry-tags"><span v-for="tag in entry.tags" :key="tag">{{ tag }}</span></div>
    </article>
    <p class="column-end">{{ label === '历练' ? '经历依据旧版 LaTeX 简历整理；2020 年后的履历待补充。' : '想法为结合旧简历的回顾提炼，时间表示相关经历，并非观点发表时间。' }}</p>
  </div>
</template>
<style scoped>
.column-scroll { height: 100%; overflow-y: auto; overscroll-behavior-y: contain; scrollbar-width: thin; scrollbar-color: #c9d1db transparent; padding: 0 22px 24px 0; box-sizing: border-box; }
.column-scroll:focus-visible { outline: 2px solid var(--lane-color); outline-offset: 3px; }
.entry { padding: 26px 0 32px; border-bottom: 1px solid #e5e9ee; }
.entry:first-child { padding-top: 8px; }
.entry-meta { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--lane-color); font-size: 12px; letter-spacing: .025em; }
.entry-number { color: #9aa5b2; font-family: ui-monospace, monospace; }
h3 { margin: 15px 0 10px; font-size: clamp(20px, 1.65vw, 25px); font-weight: 600; line-height: 1.5; letter-spacing: -.025em; color: #203044; }
.entry-context { color: #6b7889; font-size: 12px; line-height: 1.9; margin: 0 0 20px; }
.entry-text { font-size: 14px; line-height: 1.95; color: #435267; margin: 10px 0; }
.entry-highlights { padding: 10px 0 0 18px; margin: 0; font-size: 13px; color: #435267; line-height: 2; }
.entry-highlights li::marker { color: var(--lane-color); }
.entry-tags { display: flex; gap: 8px 12px; flex-wrap: wrap; margin-top: 22px; }
.entry-tags span { font-size: 11px; color: #6c7a8b; }
.entry-tags span::before { content: '#'; color: var(--lane-color); margin-right: 3px; }
.column-end { color: #7b8695; font-size: 12px; line-height: 1.9; padding: 24px 0 60px; min-height: 80%; box-sizing: border-box; }
@media (max-width: 760px) { .column-scroll { padding-right: 10px; } h3 { font-size: 20px; } }
</style>
