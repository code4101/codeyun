<script setup lang="ts">
/** Graphs referencing a document, shown in its share dialog. A link that cannot
 * be built falls back to the canonical path, never breaking the dialog. */
const props = defineProps<{ graphs: { id: string; title: string }[]; href?: (id: string) => string }>()
const fallback = (id: string) => `/notes/project-graph?doc=${encodeURIComponent(id)}`
function link(id: string) {
  try { return props.href?.(id) || fallback(id) } catch { return fallback(id) }
}
</script>
<template>
  <div v-if="graphs.length" class="share-graphs"><span>引用它的图</span><a v-for="graph in graphs" :key="graph.id" :href="link(graph.id)" target="_blank" rel="noopener">{{ graph.title }}</a></div>
</template>
<style scoped>
.share-graphs { display:flex;flex-wrap:wrap;gap:6px 10px;margin-top:12px;font-size:12px; }
.share-graphs span { color:var(--el-text-color-secondary);width:100%; }
</style>
