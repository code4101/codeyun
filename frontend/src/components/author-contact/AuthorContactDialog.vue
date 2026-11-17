<script setup lang="ts">
import { authorContactVisible } from './useAuthorContact'
</script>

<template>
  <el-dialog v-model="authorContactVisible" title="联系作者" width="max-content"
    class="author-contact-dialog" append-to-body :style="{ maxWidth: 'calc(100vw - 32px)' }">
    <p class="contact-message">欢迎微信交流：<strong>18850340559</strong>。</p>
  </el-dialog>
</template>

<style scoped>
.contact-message { margin: 4px 0 12px; line-height: 1.85; color: #334155; }
.contact-message strong { color: #111827; font-weight: 600; white-space: nowrap; }
</style>
