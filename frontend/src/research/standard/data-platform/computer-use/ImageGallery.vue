<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'

import { http } from '@/research/api/http'

/** 交付图片的缩略图墙：图片要带登录态取，逐张取成 blob 显示；只显示前 60 张，标出总数。 */
const props = defineProps<{ base: string; items: string[]; total: number }>()
const urls = ref<Record<string, string>>({})
function revoke() { Object.values(urls.value).forEach(u => URL.revokeObjectURL(u)); urls.value = {} }
watch(() => props.items, async items => {
  revoke()
  for (const path of items) {
    try {
      const res = await http.get<Blob>(`${props.base}/file`, { params: { path }, responseType: 'blob' })
      urls.value = { ...urls.value, [path]: URL.createObjectURL(res.data) }
    } catch { /* 单张取不到就空着 */ }
  }
}, { immediate: true })
onBeforeUnmount(revoke)
</script>

<template>
  <div class="gallery">
    <p v-if="total > items.length" class="note">共 {{ total }} 张，显示前 {{ items.length }} 张</p>
    <div class="grid">
      <a v-for="p in items" :key="p" :href="urls[p]" target="_blank" rel="noopener" class="cell" :title="p.split('/').slice(3).join('/')">
        <img v-if="urls[p]" :src="urls[p]" alt="" loading="lazy">
        <span>{{ p.split('/').slice(-2).join('/') }}</span>
      </a>
    </div>
  </div>
</template>

<style scoped>
.note { margin: 0 0 6px; color: #737373; font-size: 13px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
.cell { display: flex; flex-direction: column; gap: 2px; color: #737373; font-size: 11px; text-decoration: none; }
.cell img { width: 100%; aspect-ratio: 1; object-fit: cover; border: 1px solid #eee; border-radius: 3px; background: #fafafa; }
.cell span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
