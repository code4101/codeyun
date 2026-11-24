<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { createResumeImageRequest } from './resumeImageRequest'
import './resumeImageDialog.css'

const dialog = ref<HTMLDialogElement | null>(null)
const scroll = ref<HTMLElement | null>(null)
const previewUrl = ref('')
const originalUrl = ref('')
const alt = ref('')
const error = ref(false)
let imageRequest: ReturnType<typeof createResumeImageRequest> | undefined

function release() {
  imageRequest?.dispose()
  imageRequest = undefined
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
  const request = createResumeImageRequest()
  imageRequest = request
  try {
    const url = await request.read(path, true)
    if (!request.signal.aborted) originalUrl.value = url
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
