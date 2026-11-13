<script setup lang="ts">
import PaperAuthors from '@/research/components/paper/PaperAuthors.vue'
</script>

<template>
  <main class="authors-page"><PaperAuthors /></main>
</template>

<style scoped>
.authors-page { box-sizing: border-box; width: 100%; height: 100%; min-height: 0; padding: 8px 16px; }
@media (max-width: 820px) {
  .authors-page { height: auto; min-height: 100%; overflow-y: auto; }
}
</style>
