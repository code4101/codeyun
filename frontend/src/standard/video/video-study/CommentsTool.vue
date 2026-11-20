<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import api from '@/api'
type Comment = { id: string; author: string; text: string; likes: number; time: number; reply_count: number; replies: Comment[] }
const props = defineProps<{ videoId: string }>()
const emit = defineEmits<{ seek: [number] }>()
const items = ref<Comment[]>([]), page = ref(1), total = ref(0), sort = ref('hot'), loading = ref(false), error = ref('')
const threads = ref<Record<string, { page: number; total: number; items: Comment[] }>>({})
let request = 0
async function load() {
  const seq = ++request; loading.value = true; error.value = ''
  try { const { data } = await api.get(`/video-study/${props.videoId}/comments`, { params: { page: page.value, sort: sort.value }, timeout: 60000 }); if (seq === request) { items.value = data.items; total.value = data.total; threads.value = {} } }
  catch (e: any) { if (seq === request) error.value = e.response?.data?.detail || '评论加载失败' }
  finally { if (seq === request) loading.value = false }
}
async function replies(id: string) {
  if (loading.value) return
  loading.value = true; error.value = ''
  const next = (threads.value[id]?.page || 0) + 1
  try { const { data } = await api.get(`/video-study/${props.videoId}/comments`, { params: { root: id, page: next }, timeout: 60000 }); threads.value[id] = { page: next, total: data.total, items: [...(threads.value[id]?.items || []), ...data.items] } }
  catch { error.value = '回复加载失败，请重试' }
  finally { loading.value = false }
}
function parts(text: string) { return text.split(/(\b\d{1,2}:\d{2}(?::\d{2})?\b)/).map(text => ({ text, seconds: /^\d{1,2}:\d{2}(?::\d{2})?$/.test(text) ? text.split(':').reduce((n, p) => n * 60 + Number(p), 0) : null })) }
watch(sort, () => { page.value = 1; void load() })
watch(() => props.videoId, () => { page.value = 1; void load() })
onMounted(load)
</script>
<template>
 <section class="comments-tool">
  <div class="toolbar"><select v-model="sort" aria-label="评论排序"><option value="hot">热门评论</option><option value="new">最新评论</option></select><span>{{ total }} 条</span><button :disabled="loading" @click="load">刷新</button></div>
  <p v-if="error" role="alert">{{ error }} <button @click="load">重试</button></p>
  <div class="comments" :aria-busy="loading">
   <p v-if="loading">正在加载评论…</p>
   <article v-for="item in items" :key="item.id"><header><strong>{{ item.author }}</strong><small>赞 {{ item.likes }}</small></header>
    <p><template v-for="(p, i) in parts(item.text)" :key="i"><button v-if="p.seconds !== null" @click="emit('seek', p.seconds)">{{ p.text }}</button><span v-else>{{ p.text }}</span></template></p>
    <small>{{ new Date(item.time * 1000).toLocaleDateString() }}</small>
    <div class="replies"><p v-for="r in threads[item.id]?.items || item.replies" :key="r.id"><strong>{{ r.author }}：</strong>{{ r.text }}</p>
      <button v-if="item.reply_count && (!threads[item.id] || threads[item.id]!.items.length < threads[item.id]!.total)" :disabled="loading" @click="replies(item.id)">{{ threads[item.id] ? '加载更多回复' : `查看 ${item.reply_count} 条回复` }}</button></div>
   </article>
   <p v-if="!loading && !items.length && !error">暂无评论</p>
  </div>
  <div class="toolbar"><button :disabled="loading || page === 1" @click="page--; load()">上一页</button><span>第 {{ page }} 页</span><button :disabled="loading || page * 20 >= total" @click="page++; load()">下一页</button></div>
 </section>
</template>
<style scoped>
.comments-tool{height:100%;min-height:0;display:flex;flex-direction:column;font-size:13px;color:var(--reader-text)}.toolbar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px;border-bottom:1px solid var(--reader-border)}.comments{flex:1;min-height:0;overflow:auto;padding:0 12px}article{padding:14px 0;border-bottom:1px solid var(--reader-border)}header{display:flex;justify-content:space-between;gap:8px}p{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.8;margin:8px 0}small{color:var(--reader-muted);font-size:11px}.replies{margin-top:10px;padding-left:12px;border-left:2px solid var(--reader-border);font-size:12px}button{color:var(--reader-link,#46746e);border:0;background:none;cursor:pointer;font:inherit}button:disabled{opacity:.4;cursor:default}select{color:inherit;background:var(--reader-content);border:1px solid var(--reader-border);padding:4px}
</style>
