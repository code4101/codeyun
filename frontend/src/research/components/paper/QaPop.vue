<script setup lang="ts">
import MarkdownRenderer from '@/research/components/markdown/MarkdownRenderer.vue'
import '@lingnet/chat/markdown.css'
import type { QuoteThread } from './paperThreads'

/** 正文里对话图标点开的浮层：这段原文被引用过的提问和 AI 回复（多条按时间排），每条可跳到那个会话接着聊。 */
defineProps<{ list: QuoteThread[]; x: number; y: number }>()
defineEmits<{ open: [t: QuoteThread] }>()
const when = (ts?: number) => ts ? new Date(ts * (ts < 1e12 ? 1000 : 1)).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''
</script>

<template>
  <div class="qa-pop" :style="{ left: `${x}px`, top: `${y}px` }" @click.stop>
    <section v-for="(t, k) in list" :key="k" class="qa">
      <blockquote v-for="(q, j) in t.quotes" :key="j">{{ q.text }}<span v-if="q.source" class="src">{{ q.source }}</span></blockquote>
      <p v-if="t.question" class="q">{{ t.question }}</p>
      <MarkdownRenderer v-if="t.reply" class="x-md-renderer lingnet-markdown a" :markdown="t.reply" />
      <p v-else class="none">还没有回复</p>
      <footer><span>{{ when(t.ts) }}<template v-if="t.title"> · {{ t.title }}</template></span><button type="button" @click="$emit('open', t)">在对话中打开</button></footer>
    </section>
  </div>
</template>

<style scoped>
.qa-pop { position: fixed; z-index: 40; width: min(480px, calc(100vw - 16px)); max-height: min(70vh, 640px); overflow-y: auto; box-sizing: border-box; padding: 4px 12px; border: 1px solid #e5e7eb; border-radius: 10px;
  background: #fff; box-shadow: 0 8px 24px rgb(0 0 0 / 14%); font-size: 13.5px; line-height: 1.6; color: #1f2937; }
.qa { padding: 10px 0; }
.qa + .qa { border-top: 1px solid #f0f0f0; }
blockquote { display: -webkit-box; overflow: hidden; -webkit-line-clamp: 3; -webkit-box-orient: vertical; margin: 0 0 6px; padding: 4px 8px; border-left: 3px solid #e6a23c; border-radius: 4px; background: #fdf6ec; color: #606266; font-size: 12.5px; }
.src { margin-left: 6px; color: #b88230; font-size: 11.5px; }
.q { margin: 0 0 6px; font-weight: 600; white-space: pre-wrap; }
.a { font-size: 13.5px; }
.none { margin: 0; color: #9ca3af; }
footer { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: 6px; color: #9ca3af; font-size: 12px; }
footer span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
footer button { flex: none; padding: 2px 8px; border: 1px solid #d1d5db; border-radius: 4px; background: #fff; color: #2563eb; font-size: 12px; cursor: pointer; }
</style>
