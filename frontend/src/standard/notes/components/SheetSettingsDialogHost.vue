<script setup lang="ts">
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, ref, watchEffect } from 'vue'
import { SheetSettingsDialog, type SheetSettingsDialogProps } from './SheetSettingsDialog'
import type { SheetViewSettings } from './sheetViewSettings'

const props = defineProps<Pick<SheetSettingsDialogProps, 'initialSettings' | 'showMobileDefaultView' | 'columnFilterSummary' | 'hiddenColumns'>>()
const emit = defineEmits<{
  setAllColumnFilters: [enabled: boolean]
  restoreColumn: [header: string]
  cancel: []
  save: [value: SheetViewSettings]
}>()

const container = ref<HTMLElement | null>(null)
let root: Root | undefined
watchEffect(() => {
  if (!container.value) return
  root ??= createRoot(container.value)
  root.render(createElement(SheetSettingsDialog, {
    ...props,
    onSetAllColumnFilters: enabled => emit('setAllColumnFilters', enabled),
    onRestoreColumn: header => emit('restoreColumn', header),
    onCancel: () => emit('cancel'),
    onSave: value => emit('save', value),
  }))
}, { flush: 'post' })
onBeforeUnmount(() => root?.unmount())
</script>

<template>
  <Teleport to="body"><div ref="container" /></Teleport>
</template>
