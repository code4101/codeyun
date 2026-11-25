<script setup lang="ts">
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, watchEffect, ref } from 'vue'
import type { SettingNode } from '@/components/settings/settingsTree'
import { ReaderSettingsPanel } from './ReaderSettingsPanel'
import { libraryReaderTheme, type LibraryReaderTheme } from './readerTheme'

// 图谱和工作簿仍由 Vue 宿主挂载共享的 React 配置面板。
const props = defineProps<{ fontSize?: number; sections?: readonly SettingNode[]; theme?: LibraryReaderTheme; appearanceLabel?: string; themeDescription?: string }>()
const emit = defineEmits<{ fontSize: [value: number]; theme: [value: LibraryReaderTheme] }>()
const container = ref<HTMLElement | null>(null)
let root: Root | undefined
watchEffect(() => {
  if (!container.value) return
  root ??= createRoot(container.value)
  root.render(createElement(ReaderSettingsPanel, {
    ...props,
    theme: props.theme ?? libraryReaderTheme.value,
    onTheme: value => {
      if (props.theme === undefined) libraryReaderTheme.value = value
      else emit('theme', value)
    },
    onFontSize: value => emit('fontSize', value),
  }))
}, { flush: 'post' })
onBeforeUnmount(() => root?.unmount())
</script>

<template><div ref="container" /></template>
