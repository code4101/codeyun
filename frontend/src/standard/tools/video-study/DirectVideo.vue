<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
const props = defineProps<{ src: string }>()
const emit = defineEmits<{ ready: [HTMLVideoElement]; time: []; error: [] }>()
const frame = ref<HTMLIFrameElement>()
let media: HTMLVideoElement | null = null
// Static trusted document. The CDN URL is assigned as a DOM property, never HTML.
// Isolate referrer policy to media requests without changing CodeYun navigation.
const documentHtml = '<!doctype html><meta name="referrer" content="no-referrer"><style>html,body{margin:0;width:100%;height:100%;background:#101418}video{width:100%;height:100%;display:block}</style><video controls playsinline preload="metadata"></video>'
function loadFrame() {
  media = frame.value?.contentDocument?.querySelector('video') || null
  if (!media) return
  media.addEventListener('timeupdate', () => emit('time'))
  media.addEventListener('seeked', () => emit('time'))
  media.addEventListener('error', () => emit('error'))
  media.src = props.src
  emit('ready', media)
}
watch(() => props.src, src => { if (media) { media.pause(); media.src = src; media.load() } })
onBeforeUnmount(() => { if (media) { media.pause(); media.removeAttribute('src'); media.load() } })
</script>
<template><iframe ref="frame" title="B 站直连视频" :srcdoc="documentHtml" allow="autoplay; fullscreen; picture-in-picture" allowfullscreen @load="loadFrame" /></template>
<style scoped>iframe{width:100%;aspect-ratio:16/9;max-height:65vh;display:block;border:0;border-radius:12px;background:#101418}</style>
