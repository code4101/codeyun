<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
import ReaderDockLayout from './ReaderDockLayoutHost.ts'
import ReaderTabHost from './ReaderTabHost.vue'
import { useReaderWorkspace } from './useReaderWorkspace'
import { useReaderContextMenu } from './useReaderContextMenu'
import { readerTabKey } from './readerWorkspaceState'

const props = defineProps<{ mounted: ReadonlySet<string>; target: HTMLElement | null; readerScope: string | number }>()
const BookshelfView = defineAsyncComponent(() => import('./BookshelfView.vue').then(module => module.default))
const workspace = useReaderWorkspace()
const openContextMenu = useReaderContextMenu()
</script>

<template>
  <div class="workspace-readers">
    <Teleport v-if="workspace.shelfOpen" :key="props.readerScope" :to="props.target" :disabled="!props.target">
      <div v-show="workspace.shelfActive && props.target" class="workspace-shelf">
        <div class="workspace-shelf-content"><BookshelfView /></div>
      </div>
    </Teleport>
    <template v-for="tab in workspace.state.tabs" :key="`${props.readerScope}:${readerTabKey(tab)}`">
      <ReaderTabHost v-if="props.mounted.has(readerTabKey(tab))" v-show="readerTabKey(tab) === workspace.state.active"
        :tab="tab" :active="readerTabKey(tab) === workspace.state.active" />
    </template>
    <ReaderDockLayout v-if="!workspace.state.tabs.length" :dock="workspace.dock" @context-menu="openContextMenu">
      <button class="empty-open-shelf" @click="workspace.openShelf()">打开书架</button>
      <div class="workspace-empty">打开书架，选择一本书开始阅读。</div>
    </ReaderDockLayout>
  </div>
</template>
