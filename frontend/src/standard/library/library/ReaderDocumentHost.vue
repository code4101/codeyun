<script setup lang="ts">
import { defineAsyncComponent } from 'vue'
import { useReaderWorkspace } from './useReaderWorkspace'

const props = defineProps<{ target: HTMLElement | null; readerScope: string | number }>()
const BookshelfView = defineAsyncComponent(() => import('./BookshelfView.vue').then(module => module.default))
const workspace = useReaderWorkspace()
</script>

<template>
  <div class="workspace-readers">
    <Teleport v-if="workspace.shelfOpen" :key="props.readerScope" :to="props.target" :disabled="!props.target">
      <div v-show="workspace.shelfActive && props.target" class="workspace-shelf">
        <div class="workspace-shelf-content"><BookshelfView /></div>
      </div>
    </Teleport>
  </div>
</template>
