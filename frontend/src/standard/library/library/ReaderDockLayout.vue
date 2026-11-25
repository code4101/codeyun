<script setup lang="ts">
import { useUiPresentation } from '@/router/useUiPresentation'
const { showWorkbench } = useUiPresentation()
import { VueWorkbenchDockHost as DockWorkspace } from '@/components/docking/VueWorkbenchDockHost'
import type { DockController } from '@/components/docking/useDockLayout'
import { computed, inject, onBeforeUnmount, shallowRef, watchPostEffect } from 'vue'
import { readerCentralViewContext, readerTabContext } from './readerWorkspaceContext'
import { useReaderWorkspace } from './useReaderWorkspace'
import { useReaderPresentation } from './readerPresentation'
const presentation = useReaderPresentation()
const workspaceTab = inject(readerTabContext, null)
const centralView = inject(readerCentralViewContext, null)
const workspace = useReaderWorkspace()
const props = defineProps<{ dock: DockController; fontSize?: number }>()
const emit = defineEmits<{ resized: []; contextMenu: [event: MouseEvent]; fontSize: [value: number] }>()
const shelfTarget = shallowRef<HTMLElement | null>(null)
const headerTarget = shallowRef<HTMLElement | null>(null)
const settingsTarget = shallowRef<HTMLElement | null>(null)
const onFontSize = (value: number) => emit('fontSize', value)
watchPostEffect(() => {
  if (centralView && (workspaceTab?.active.value ?? true) && shelfTarget.value) {
    centralView.target.value = shelfTarget.value
    centralView.header.value = headerTarget.value
    centralView.settings.value = settingsTarget.value && { element: settingsTarget.value, fontSize: props.fontSize, onFontSize }
  }
})
onBeforeUnmount(() => {
  if (centralView && centralView.target.value === shelfTarget.value) {
    centralView.target.value = null
    centralView.header.value = null
    centralView.settings.value = null
  }
})
// 设置由菜单打开为中央标签；复用阅读器提供的配置面板，保留各阅读器的上下文配置项。
const showSettings = computed(() => centralView && (workspaceTab?.active.value ?? true) && workspace.settingsActive)
</script>
<template>
  <DockWorkspace :dock="dock" content-scroll="auto" :content-only="!showWorkbench || presentation?.active.value" @resized="emit('resized')" @context-menu="emit('contextMenu', $event)">
    <template v-for="name in Object.keys($slots).filter(name => !['default', 'content-header'].includes(name))" #[name]="scope"><slot :name="name" v-bind="scope ?? {}" /></template>
    <template #content-header>
      <div v-if="centralView" v-show="showWorkbench && !presentation?.active.value" ref="headerTarget" />
    </template>
    <template #default>
      <div v-if="centralView" ref="shelfTarget" v-show="centralView.shelfActive.value" class="reader-functional-content" />
      <div v-if="centralView" v-show="showSettings" ref="settingsTarget" class="reader-settings-content" />
      <template v-if="centralView">
        <div v-show="!centralView.shelfActive.value && !showSettings" class="reader-document-content"><slot /></div>
      </template>
      <slot v-else />
    </template>
  </DockWorkspace>
</template>

<style scoped>
.reader-functional-content { display: flex; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.reader-settings-content { display: flex; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
/* 正文有独立的有限空间，不能通过内容高度改变标签栏或周围工具。
   已有内部滚动区的阅读器继续自行滚动；普通长文也有兜底滚动区。
   标签栏放在固定 header，切功能页只隐藏，不重建。 */
.reader-document-content { display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0; overflow: auto; overscroll-behavior: contain; }
</style>
