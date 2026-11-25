<template>
  <div style="display: contents">
    <div ref="reactEditorHost" style="display: contents" />
    <Teleport v-if="slotTargets.actions && scope" :to="slotTargets.actions">
      <slot name="actions" :note="scope.note" :readonly="scope.readonly" />
    </Teleport>
    <Teleport v-if="slotTargets['meta-actions'] && scope" :to="slotTargets['meta-actions']">
      <slot name="meta-actions" :note="scope.note" :readonly="scope.readonly" />
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, shallowRef, useSlots, watchEffect } from 'vue';
import { ElMessage } from 'element-plus';
import { createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import type { NoteNode } from '@/api/notes';
import { submitConversationDraft } from '@/api/agentTasks';
import { useDocumentAgentTasks } from '../../agent-tasks/documentAgentTasks';
import type { NoteEditorOptions } from '../noteEditorSession';
import { SharedNoteEditor, type SharedNoteEditorHandle, type EditorScope } from './SharedNoteEditor';
import { EditorSlotOutlet, type EditorSlot, type BindEditorSlot } from './SharedNoteEditorView';

const props = defineProps<NoteEditorOptions>();
const emit = defineEmits<{
  (e: 'update:modelValue', note: NoteNode): void;
  (e: 'change', note: NoteNode): void;
  (e: 'draft-change', note: NoteNode): void;
  (e: 'dirty-change', dirty: boolean): void;
  (e: 'edit-body'): void;
}>();


const reactEditorHost = shallowRef<HTMLDivElement | null>(null);
const slotTargets = shallowRef<Partial<Record<EditorSlot, HTMLDivElement>>>({});
const scope = shallowRef<EditorScope>();
const dirty = shallowRef(false);
const slots = useSlots();
const agent = { connect: useDocumentAgentTasks, submit: submitConversationDraft };
let root: Root | undefined;
let editor: SharedNoteEditorHandle | null = null;
let unmounting = false;

const bindSlot: BindEditorSlot = (name, node) => {
  if (unmounting || slotTargets.value[name] === (node ?? undefined)) return;
  slotTargets.value = { ...slotTargets.value, [name]: node ?? undefined };
};
const outlet = (name: EditorSlot) => slots[name] ? createElement(EditorSlotOutlet, { name, bind: bindSlot }) : null;
const bindEditor = (handle: SharedNoteEditorHandle | null) => { editor = handle; };

watchEffect(() => {
  if (!reactEditorHost.value) return;
  root ??= createRoot(reactEditorHost.value);
  root.render(createElement(SharedNoteEditor, {
    ...props, ref: bindEditor, outlet, agent,
    onScope: value => { if (!unmounting) scope.value = value; },
    notice: ({ kind, message }) => { if (!unmounting) ElMessage[kind](message); },
    onUpdate: note => { if (!unmounting) emit('update:modelValue', note); },
    onSaved: note => { if (!unmounting) emit('change', note); },
    onDraft: note => { if (!unmounting) emit('draft-change', note); },
    onEditBody: () => { if (!unmounting) emit('edit-body'); },
    onDirty: value => {
      if (unmounting) return;
      dirty.value = value;
      emit('dirty-change', value);
    },
  }));
}, { flush: 'post' });

defineExpose({
  flush: () => editor?.flush() ?? Promise.resolve(true),
  organize: async () => {
    if (!editor) throw new Error('请先切换到 Plate 正文编辑模式');
    return editor.organize();
  },
  focus: () => editor?.focus() ?? false,
  hasUnsavedChanges: dirty,
});

onBeforeUnmount(() => {
  unmounting = true;
  editor?.dispose();
  queueMicrotask(() => root?.unmount());
});
</script>
