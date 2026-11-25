<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useUserStore } from '@/store/userStore'

type Bridge = { update(token: string | null): Promise<void>; dispose(): Promise<void> }
const store = useUserStore()
const route = useRoute()
const url = ref('')
const error = ref('')
let bridge: Bridge | undefined
let disposed = false

function close() {
  disposed = true
  void bridge?.dispose()
}
watch(() => store.token, token => { void bridge?.update(token) })
onMounted(async () => {
  try {
    const moduleUrl = '/cluster/lingnet-preview/host-preview.js'
    const { createHostPreview } = await import(moduleUrl)
    if (disposed) return
    bridge = createHostPreview((frameUrl: string, message: string) => {
      url.value = frameUrl
      error.value = message
    }, route.hash) as Bridge
    void bridge.update(store.token)
  } catch { if (!disposed) error.value = '灵网二代预演服务不可用' }
})
onBeforeUnmount(close)
</script>

<template>
  <div class="lingnet2-preview">
    <iframe v-if="url" :src="url" title="灵网二代隔离预演" />
    <p v-else-if="error" role="alert">{{ error }}</p>
    <p v-else role="status">正在连接灵网二代隔离预演</p>
  </div>
</template>

<style scoped>
.lingnet2-preview { display: flex; flex: 1; height: 100%; min-height: 0; }
iframe { flex: 1; width: 100%; border: 0; }
</style>
