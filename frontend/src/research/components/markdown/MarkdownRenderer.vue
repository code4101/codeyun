<script setup lang="ts">
/** 全站 md 渲染入口：x-markdown-vue 渲染前先过中文加粗修正（与灵网会话同一份 fixCjkEmphasis），
 *  否则 `**结论：**正文` 这类写法会露出星号。其余属性原样透传。页面一律用它，别直接引 x-markdown-vue。 */
import { computed } from 'vue'
import { MarkdownRenderer as XMarkdown } from 'x-markdown-vue'
import { fixCjkEmphasis } from '@lingnet/chat/cjkEmphasis'

const props = defineProps<{ markdown: string }>()
const text = computed(() => fixCjkEmphasis(props.markdown ?? ''))
</script>

<template>
  <XMarkdown :markdown="text" />
</template>
