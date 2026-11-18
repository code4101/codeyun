<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import api from '@/api'

const dialog = ref<HTMLDialogElement | null>(null)
const scroll = ref<HTMLElement | null>(null)
const previewUrl = ref('')
const originalUrl = ref('')
const alt = ref('')
const error = ref(false)
let controller: AbortController | undefined
let objectUrl = ''

function release() {
  controller?.abort()
  if (objectUrl) URL.revokeObjectURL(objectUrl)
  objectUrl = ''
  previewUrl.value = ''
  originalUrl.value = ''
  error.value = false
}

async function show(path: string, preview: string, description: string) {
  if (!dialog.value || dialog.value.open) return
  release()
  previewUrl.value = preview
  alt.value = description
  dialog.value.showModal()
  scroll.value?.scrollTo(0, 0)
  const request = new AbortController()
  controller = request
  try {
    const { data } = await api.get<Blob>(path, { responseType: 'blob', signal: request.signal })
    if (request.signal.aborted) return
    objectUrl = URL.createObjectURL(data)
    const image = new Image()
    image.src = objectUrl
    await image.decode()
    if (!request.signal.aborted) originalUrl.value = image.src
  } catch {
    if (!request.signal.aborted) error.value = true
  }
}

onBeforeUnmount(release)
defineExpose({ show })
</script>

<template>
  <dialog ref="dialog" class="original-dialog" aria-label="高清原图" @close="release">
    <form method="dialog" class="original-toolbar">
      <span v-if="error" role="alert">高清图加载失败</span>
      <span v-else role="status">{{ originalUrl ? '' : '正在加载高清图…' }}</span>
      <button type="submit" class="original-close" autofocus>关闭</button>
    </form>
    <div ref="scroll" class="original-scroll" tabindex="0" aria-label="简历图片">
      <img v-if="originalUrl || previewUrl" :src="originalUrl || previewUrl" :alt="alt" decoding="async">
    </div>
  </dialog>
</template>

<style scoped>
.original-dialog { box-sizing: border-box; width: min(calc(100% - 24px), 1100px); max-width: none; height: 94dvh; max-height: none; padding: 0; border: 0; border-radius: 8px; overflow: hidden; background: white; }
.original-dialog[open] { display: grid; grid-template-rows: auto minmax(0, 1fr); }
.original-dialog::backdrop { background: #172a3d99; }
.original-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 6px 10px 6px 14px; border-bottom: 1px solid #dce4ed; color: #526376; font-size: 13px; }
.original-close { flex: none; padding: 5px 9px; border: 0; border-radius: 4px; background: transparent; color: #203044; cursor: pointer; font: inherit; }
.original-close:hover, .original-close:focus-visible { background: #edf2f7; }
.original-scroll { overflow: auto; overscroll-behavior: contain; scrollbar-gutter: stable; }
.original-dialog img { display: block; width: 100%; height: auto; }
</style>
