<script setup lang="ts">
import { resumeDateLabel, type ResumeEntry } from './resume'
defineProps<{ entry: ResumeEntry; index: number }>()
</script>
<template>
    <article class="entry">
      <div class="entry-meta"><span>{{ resumeDateLabel(entry) }}</span><span class="entry-number">{{ String(index + 1).padStart(2, '0') }}</span></div>
      <h3>{{ entry.title }}</h3>
      <p class="entry-context">{{ entry.context }}</p>
      <p v-for="paragraph in entry.paragraphs" :key="paragraph" class="entry-text">{{ paragraph }}</p>
      <ul v-if="entry.highlights" class="entry-highlights"><li v-for="highlight in entry.highlights" :key="highlight">{{ highlight }}</li></ul>
      <div class="entry-tags"><span v-for="tag in entry.tags" :key="tag">{{ tag }}</span></div>
    </article>
</template>
<style scoped>
.entry { margin-bottom: 32px; padding-bottom: 24px; border-bottom: 1px solid #e5e9ee; scroll-margin-top: 68px; }
.entry-meta { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--lane-color); font-size: 12px; line-height: 16px; font-variant-numeric: tabular-nums; }
.entry-number { color: #9aa5b2; font-family: ui-monospace, monospace; }
h3 { margin: 15px 0 10px; font-size: clamp(20px, 1.65vw, 25px); font-weight: 600; line-height: 1.5; letter-spacing: -.025em; color: #203044; }
.entry-context { color: #6b7889; font-size: 12px; line-height: 1.9; margin: 0 0 20px; }
.entry-text { font-size: 14px; line-height: 1.95; color: #435267; margin: 10px 0; }
.entry-highlights { padding: 10px 0 0 18px; margin: 0; font-size: 13px; color: #435267; line-height: 2; }
.entry-highlights li::marker { color: var(--lane-color); }
.entry-tags { display: flex; gap: 8px 12px; flex-wrap: wrap; margin-top: 22px; }
.entry-tags span { font-size: 11px; color: #6c7a8b; }
.entry-tags span::before { content: '#'; color: var(--lane-color); margin-right: 3px; }
@media (max-width: 760px) { h3 { font-size: 20px; } }
</style>
