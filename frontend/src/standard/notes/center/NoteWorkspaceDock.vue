<template>
  <DockWorkspace :dock="dock" mobile-tools content-scroll="hidden">
    <template v-for="name in forwardedSlots" #[name]><slot :name="name" /></template>
    <template #details>
      <NoteDetailPanel v-if="noteId" :key="`${activeTabId}:${noteId}`"
        :note-id="noteId" editor-layout="fill"
        v-on="eventHandlers" />
      <el-empty v-else description="请选择一个节点" />
    </template>
    <slot />
  </DockWorkspace>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, toRef, useSlots } from 'vue';
import DockWorkspace from '@/components/docking/DockWorkspace.vue';
import type { DockController } from '@/components/docking/useDockLayout';
import { provideNoteDetailsWorkspace } from './noteDetailsWorkspace';

const props = defineProps<{ dock: DockController; activeTabId: string }>();
const NoteDetailPanel = defineAsyncComponent(() => import('@/components/NoteDetailPanel.vue'));
const source = provideNoteDetailsWorkspace(toRef(props, 'activeTabId'), open => {
  if (open) props.dock.open('details'); else props.dock.close('details');
});
const noteId = computed(() => source.value?.noteId.value ?? '');
// Bind the originating view's functions to this editor vnode. A late save from
// an outgoing tab must never be routed through the new active view's callbacks.
const eventHandlers = computed(() => ({
  update: source.value?.update, delete: source.value?.remove, create: source.value?.create,
}));
const forwardedSlots = Object.keys(useSlots()).filter(name => name !== 'default' && name !== 'details');
</script>
