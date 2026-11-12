<script setup lang="ts">
import type { PaperToolAction } from './paperTools'

defineProps<{ tools: PaperToolAction[] }>()
defineEmits<{ open: [id: string] }>()
</script>

<template>
  <nav v-if="tools.length" class="paper-tool-actions" aria-label="论文学习工具">
    <button v-for="tool in tools" :key="tool.id" type="button" :aria-label="`打开${tool.title}`" @click="$emit('open', tool.id)">
      <span class="icon" aria-hidden="true">{{ tool.icon }}</span>
      <span class="copy">
        <strong>{{ tool.title }}</strong>
        <small v-if="tool.description">{{ tool.description }}</small>
      </span>
      <span class="arrow" aria-hidden="true">›</span>
    </button>
  </nav>
</template>

<style scoped>
.paper-tool-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.paper-tool-actions button{display:inline-flex;align-items:center;gap:9px;min-height:42px;padding:6px 10px 6px 7px;border:1px solid #ddd6fe;border-radius:8px;background:#faf5ff;color:#5b21b6;text-align:left;cursor:pointer;transition:border-color .15s,background .15s,box-shadow .15s}
.paper-tool-actions button:hover,.paper-tool-actions button:focus-visible{border-color:#a78bfa;background:#f5f3ff;box-shadow:0 0 0 3px #ede9fe}
.paper-tool-actions .icon{display:grid;place-items:center;align-self:stretch;width:30px;min-height:30px;border-radius:6px;background:#ede9fe;font-size:15px;font-weight:650}
.paper-tool-actions .copy{display:flex;flex-direction:column;gap:1px;min-width:0}
.paper-tool-actions strong{font-size:13px;font-weight:600;line-height:1.35}
.paper-tool-actions small{font-size:11.5px;font-weight:400;line-height:1.35;color:#6b7280}
.paper-tool-actions .arrow{margin-left:2px;color:#8b5cf6;font-size:20px;line-height:1}
</style>
