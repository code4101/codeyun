<script setup lang="ts">
import { Download } from '@element-plus/icons-vue'

/** 「下载 md」小按钮：把当前文档原文存成 <标题>.md。凡是在页面上读 md 文档的地方都放一个。 */
const props = defineProps<{ markdown: string; title: string }>()

function download() {
  const name = (props.title.trim() || '文档').replace(/[\\/:*?"<>|]/g, '_')
  const url = URL.createObjectURL(new Blob([props.markdown], { type: 'text/markdown;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name.endsWith('.md') ? name : `${name}.md`
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <button type="button" class="download-md" title="下载 Markdown 原文" @click="download">
    <el-icon><Download /></el-icon>下载 md
  </button>
</template>

<style scoped>
.download-md {
  display: inline-flex; align-items: center; gap: 4px; padding: 4px 8px; border: 0; border-radius: 4px;
  background: transparent; color: #8a97a8; font: inherit; font-size: 13px; line-height: 1.4; white-space: nowrap; cursor: pointer;
  transition: color .15s, background-color .15s;
}
.download-md:hover { color: var(--el-color-primary, #409eff); background: #f0f5ff; }
</style>
