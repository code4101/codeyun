<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import api from '@/api'
import ResourceExplorer from '@/components/resource-explorer/ResourceExplorer.vue'
defineProps<{ selectedId: string }>()
const emit = defineEmits<{ open: [id: string] }>()
const items = ref<{ id: string; title: string; duration: number }[]>([])
const query = ref(''), error = ref(''), loading = ref(false)
const nodes = computed(() => items.value.filter(item => `${item.title} ${item.id}`.toLowerCase().includes(query.value.trim().toLowerCase()))
  .map(item => ({ id: item.id, name: item.title, kind: 'file' as const })))
async function load() {
  loading.value = true; error.value = ''
  try { items.value = (await api.get('/video-study')).data.items }
  catch { error.value = '资源加载失败' }
  finally { loading.value = false }
}
onMounted(load)
</script>
<template>
  <section class="video-resources">
    <div class="resource-filter"><input v-model="query" type="search" placeholder="搜索视频…" aria-label="搜索视频资源"><button title="刷新资源" aria-label="刷新资源" :disabled="loading" @click="load">↻</button></div>
    <p v-if="error" role="alert">{{ error }} <button @click="load">重试</button></p>
    <div class="resource-list"><ResourceExplorer :nodes="nodes" :selected-id="selectedId" label="视频资源" @open="emit('open', $event.id)" /></div>
    <p v-if="!loading && !error && !nodes.length">{{ query ? '没有匹配的视频' : '暂无视频资源' }}</p>
    <footer>{{ items.length }} 个视频</footer>
  </section>
</template>
<style scoped>
.video-resources{display:flex;flex-direction:column;flex:1;min-height:0;height:100%;font-size:12px}.resource-list{flex:1;min-height:0;overflow:auto}.resource-filter{display:flex;gap:4px;padding:7px 8px}.resource-filter input{min-width:0;flex:1;padding:6px;border:1px solid var(--reader-border);background:var(--reader-content);color:var(--reader-text)}button{border:0;background:none;color:var(--reader-link);cursor:pointer;font:inherit}footer,p{margin:0;padding:8px;color:var(--reader-muted)}footer{border-top:1px solid var(--reader-border)}
</style>
