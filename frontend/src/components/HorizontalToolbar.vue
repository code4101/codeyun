<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { mountHorizontalToolbar } from './horizontalToolbar'

const root = ref<HTMLElement>()
let dispose: (() => void) | undefined
onMounted(() => { if (root.value) dispose = mountHorizontalToolbar(root.value) })
onBeforeUnmount(() => dispose?.())
</script>

<template>
  <div ref="root" class="horizontal-toolbar" role="toolbar" aria-label="编辑工具"><slot /></div>
</template>
