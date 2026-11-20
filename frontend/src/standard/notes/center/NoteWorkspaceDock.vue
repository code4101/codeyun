<template>
  <DockWorkspace :dock="dock" mobile-tools content-scroll="hidden">
    <template v-for="name in forwardedSlots" #[name]><slot :name="name" /></template>
    <template #details-title>
      <div ref="titleTarget" class="detail-title-target" />
      <span class="detail-title-fallback">{{ selectedTitle }}</span>
    </template>
    <template #details-actions><div ref="actionsTarget" class="detail-actions-target" /></template>
    <template #details>
      <div ref="bodyTarget" class="detail-body-target" />
      <el-empty v-if="!noteId" description="请选择一个节点" />
    </template>
    <template #node-tools>
      <div ref="utilitiesTarget" class="node-utilities-target" />
      <el-empty v-if="!noteId" description="请选择一个节点" />
    </template>
    <slot />
  </DockWorkspace>
  <!-- One editor survives Tool switches. Its body may stay hidden while auxiliary
       actions/history are teleported into their own independent Tool Panel. -->
  <div class="detail-editor-staging">
    <Teleport :to="bodyTarget || 'body'" :disabled="!bodyTarget">
      <NoteDetailPanel v-if="noteId && (bodyTarget || utilitiesTarget)" :key="`${activeTabId}:${noteId}`"
        :note-id="noteId" editor-layout="fill"
        :header-targets="{ title: titleTarget, actions: actionsTarget }"
        :tool-targets="{ utilities: utilitiesTarget }"
        v-on="eventHandlers" />
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, defineComponent, h, ref, toRef, useSlots, watch } from 'vue';
import { useNoteStore } from '@/api/notes';
import { useUserStore } from '@/store/userStore';
import { noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs';
import DockWorkspace from '@/components/docking/DockWorkspace.vue';
import type { DockController } from '@/components/docking/useDockLayout';
import { provideNoteDetailsWorkspace } from './noteDetailsWorkspace';

const props = defineProps<{ dock: DockController; activeTabId: string }>();
const bodyTarget = ref<HTMLElement | null>(null);
const utilitiesTarget = ref<HTMLElement | null>(null);
const titleTarget = ref<HTMLElement | null>(null);
const actionsTarget = ref<HTMLElement | null>(null);
// The editor is a lazy bundle: keep its loading/failure states visible inside
// the tool, including when a deployment or interrupted connection breaks it.
const LoadingPanel = defineComponent(() => () => h('div', { class: 'detail-module-state', role: 'status' }, '加载正文中…'));
const FailedPanel = defineComponent(() => () => h('div', { class: 'detail-module-state', role: 'alert' }, [
  '正文组件加载失败 ', h('button', { type: 'button', onClick: () => window.location.reload() }, '重新加载'),
]));
const NoteDetailPanel = defineAsyncComponent({
  suspensible: false,
  loader: () => import('@/features/notes/components/NoteDetailPanel.vue'),
  loadingComponent: LoadingPanel, errorComponent: FailedPanel, delay: 0, timeout: 30_000,
});
const userStore = useUserStore();
const owner = noteWorkspaceOwner(userStore.user?.id, userStore.token);
const source = provideNoteDetailsWorkspace(toRef(props, 'activeTabId'), (open, exclusive) => {
  if (open) props.dock.open('details', { exclusive }); else props.dock.close('details');
}, { storageKey: `codeyun.notes.details-selection.v1:${owner}` });
const noteId = computed(() => source.value?.noteId.value ?? '');
const noteStore = useNoteStore();
const selectedTitle = computed(() => noteStore.getNoteById(noteId.value)?.title || '节点正文');
watch(noteId, id => { if (id) void noteStore.fetchNoteDetail(id, { silent: true }); }, { flush: 'sync' });
// Bind the originating view's functions to this editor vnode. A late save from
// an outgoing tab must never be routed through the new active view's callbacks.
const eventHandlers = computed(() => ({
  update: source.value?.update, delete: source.value?.remove, create: source.value?.create,
}));
const forwardedSlots = Object.keys(useSlots()).filter(name => !['default', 'details', 'details-title', 'details-actions', 'node-tools'].includes(name));
</script>

<style scoped>
.detail-editor-staging{display:none}
.detail-body-target{display:flex;flex-direction:column;flex:1;min-height:0;overflow:hidden}
.node-utilities-target{display:flex;flex-direction:column;flex:1;min-height:0;overflow:hidden}

.detail-module-state{padding:32px 12px;text-align:center}
.detail-title-target{display:flex;flex:1 1 0%;width:0;max-width:100%;min-width:0;overflow:hidden}
.detail-title-target:empty{display:none}
.detail-title-target:not(:empty)+.detail-title-fallback{display:none}
.detail-title-fallback{overflow:hidden;white-space:nowrap;text-overflow:clip}
.detail-actions-target{display:flex;align-items:center;flex:none}
</style>
