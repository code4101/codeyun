<script setup lang="ts">
import MarkdownContent from '@lingnet/MarkdownContent.vue'

defineProps<{ markdown: string }>()
</script>

<template>
  <MarkdownContent :markdown="markdown" />
</template>
