<template>
  <div class="note-detail-panel">
    <div v-if="loadFailed" class="detail-load-error" role="alert">
      <span>正文加载失败</span>
      <el-button size="small" @click="loadNote(props.noteId, ++loadRequestToken)">重试</el-button>
    </div>
    <SharedNoteEditor
      v-else
      :model-value="currentNote"
      :header-targets="props.headerTargets"
      :tool-targets="props.toolTargets"
      :loading="Boolean(props.noteId) && isFetchingContent"
      :empty-text="props.noteId ? '节点未就绪' : '未选择节点'"
      :readonly="currentNote?.can_edit === false"
      :show-private-toggle="true"
      :editor-layout="props.editorLayout"
      :body-reading="bodyReading || currentNote?.can_edit === false"
      :on-save="handleSave"
      :on-save-keepalive="handleSaveKeepalive"
      @draft-change="handleDraftChange"
      @change="handleEditorChange"
      @edit-body="bodyReading = false"
    >
      <template #actions="{ note, readonly }">
        <el-button
          v-if="note && !readonly"
          size="small"
          text
          class="body-mode-switch"
          :icon="bodyReading ? EditPen : View"
          :title="bodyReading ? '切换到编辑模式' : '切换到只读模式'"
          @click="bodyReading = !bodyReading"
        >
          {{ bodyReading ? '编辑' : '只读' }}
        </el-button>
        <VueNoteTitleActionsHost
          v-if="note"
          compact
          :readonly="readonly"
          :doc-href="resolveDocHref(note)"
          :show-doc-link="userStore.isAuthenticated"
          :show-share="userStore.isAuthenticated"
          :can-share="userStore.isAuthenticated && canManageDocAccess"
          :can-copy="!readonly"
          :can-delete="!readonly"
          @share="openShareDialog"
          @copy="showCopyDialog = true"
          @delete="deleteCurrentNote"
        />
        <slot name="actions" />
      </template>

      <template #meta-actions="{ readonly }">
        <el-tooltip v-if="(currentNote?.format_type ?? 'html') === 'html'" content="将当前文档从HTML转为Markdown格式进行编辑(实验性)" placement="top">
          <el-button
            size="small"
            type="warning"
            :disabled="readonly || !currentNote"
            @click="convertToMarkdown"
          >
            转为 MD
          </el-button>
        </el-tooltip>
        <el-tooltip content="根据当前标题和已标注条目识别分类、形态" placement="top">
          <el-button
            size="small"
            :icon="MagicStick"
            :loading="aiCategorizing"
            :disabled="readonly || !currentNote || !userStore.isAuthenticated"
            @click="categorizeCurrentNote"
          >
            AI分类
          </el-button>
        </el-tooltip>
        <el-tooltip content="全景图：展示该节点所在的完整关联网络" placement="top">
          <el-button
            size="small"
            class="graph-link-button"
            :disabled="readonly || !hasConnections"
            @click="openPlanetaryGraph('planetary')"
          >
            行星图
          </el-button>
        </el-tooltip>
        <el-tooltip content="衍生图：仅展示该节点向下延伸的发展网络（忽略来源）" placement="top">
          <el-button
            size="small"
            :disabled="readonly || !hasOutConnections"
            @click="openPlanetaryGraph('satellite')"
          >
            卫星图
          </el-button>
        </el-tooltip>
      </template>
    </SharedNoteEditor>

    <NoteCopyDialog
      v-if="currentNote"
      v-model="showCopyDialog"
      :source-note="currentNote"
      @success="handleCopySuccess"
    />

    <VueNoteDocAccessHost
      v-if="currentNote"
      v-model="showAccessDialog"
      :note-ref="getDocRouteRef(currentNote)"
      :title="currentNote.title"
      @update:access="handleAccessUpdate"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, inject, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { noteWorkspaceNavigationKey } from '@/features/notes/noteWorkspaceNavigation';
import { EditPen, MagicStick, View } from '@element-plus/icons-vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import axios from 'axios';
import SharedNoteEditor from './SharedNoteEditor.vue';
import type { NoteEditorHeaderTargets, NoteEditorToolTargets } from '@/features/notes/noteEditorHeader';
import NoteCopyDialog from './NoteCopyDialog.vue';
import { VueNoteDocAccessHost } from './VueNoteDocAccessHost';
import { VueNoteTitleActionsHost } from './VueNoteTitleActionsHost';
import { noteKey, useNoteStore, type NoteDocResourceAccess, type NoteNode } from '@/api/notes';
import { useUserStore } from '@/store/userStore';
import { putJsonKeepalive } from '@/utils/keepaliveRequest';
import type { EditableNoteExpectedFields, EditableNoteFieldName, EditableNotePatch } from '@/features/notes/noteAutoSave';
import { createSaveMutationId, getSaveClientInstanceId } from '@/utils/saveMutationIdentity';
import TurndownService from 'turndown';

const props = withDefaults(defineProps<{
  noteId: string;
  headerTargets?: NoteEditorHeaderTargets;
  toolTargets?: NoteEditorToolTargets;
  editorLayout?: 'fill' | 'flow';
}>(), {
  editorLayout: 'fill'
});

const emit = defineEmits<{
  (e: 'update', note: NoteNode): void;
  (e: 'delete', noteId: string): void;
  (e: 'create', note: NoteNode): void;
}>();

const navigation = inject(noteWorkspaceNavigationKey);
const noteStore = useNoteStore();
const userStore = useUserStore();
const currentNote = ref<NoteNode | undefined>();
const isFetchingContent = ref(false);
const loadFailed = ref(false);
const showCopyDialog = ref(false);
const showAccessDialog = ref(false);
const aiCategorizing = ref(false);
const bodyReading = ref(false);
let loadRequestToken = 0;

const hasConnections = computed(() => (currentNote.value?.edge_count ?? 0) > 0);
const hasOutConnections = computed(() => (currentNote.value?.out_degree ?? 0) > 0);
const canManageDocAccess = computed(() => (
  currentNote.value
    ? (currentNote.value.access?.capabilities.can_manage_access ?? currentNote.value.can_edit !== false)
    : false
));

const getDocRouteRef = (note: Pick<NoteNode, 'id' | 'numeric_id'>) => (
  note.numeric_id && note.numeric_id > 0 ? String(note.numeric_id) : noteKey(note.id)
);
const resolveDocHref = (note: Pick<NoteNode, 'id' | 'numeric_id'>) => {
  const id = getDocRouteRef(note);
  return navigation?.documentHref(id) ?? `/doc/${encodeURIComponent(id)}`;
};

const toApiPatch = (patch: EditableNotePatch | Partial<NoteNode>) => {
  const outgoing = { ...patch } as Record<string, any>;
  if (typeof outgoing.start_at === 'number' && outgoing.start_at > 10000000000) outgoing.start_at /= 1000;
  if (typeof outgoing.expected_fields?.start_at === 'number' && outgoing.expected_fields.start_at > 10000000000) {
    outgoing.expected_fields = { ...outgoing.expected_fields, start_at: outgoing.expected_fields.start_at / 1000 };
  }
  return outgoing;
};

const cloneNoteForDetail = (note: NoteNode): NoteNode => JSON.parse(JSON.stringify({
  ...note,
  content: note.content || '',
  private_level: note.private_level ?? 0
}));

const openPlanetaryGraph = (mode: 'planetary' | 'satellite' = 'planetary') => {
  if (!currentNote.value) return;
  const suffix = mode === 'satellite' ? '卫星图' : '行星图';
  noteStore.addTab({
    id: `planet-${noteKey(currentNote.value.id)}-${mode}`,
    label: `${currentNote.value.title ? currentNote.value.title.slice(0, 8) : 'Untitled'} - ${suffix}`,
    type: 'planet',
    data: { noteId: noteKey(currentNote.value.id), mode },
    closable: true
  });
};

const loadNote = async (id: string, requestToken: number) => {
  showCopyDialog.value = false;
  bodyReading.value = false;
  currentNote.value = undefined;
  isFetchingContent.value = true;
  loadFailed.value = false;

  const detailed = await noteStore.fetchNoteDetail(id, { silent: true });
  if (requestToken !== loadRequestToken || props.noteId !== id) return;

  isFetchingContent.value = false;
  if (!detailed) {
    loadFailed.value = true;
    return;
  }

  const note = noteStore.getNoteById(id) || detailed;
  currentNote.value = cloneNoteForDetail({
    ...note,
    content: detailed.content || '',
    private_level: detailed.private_level ?? note.private_level ?? 0
  });
};

watch(() => props.noteId, async newId => {
  const requestToken = ++loadRequestToken;

  if (!newId) {
    currentNote.value = undefined;
    bodyReading.value = false;
    isFetchingContent.value = false;
    loadFailed.value = false;
    showCopyDialog.value = false;
    return;
  }

  await loadNote(newId, requestToken);
}, { immediate: true });

watch(
  () => {
    if (!props.noteId || !currentNote.value || noteKey(currentNote.value.id) !== props.noteId) return null;
    const note = noteStore.getNoteById(props.noteId);
    if (!note || note.content === undefined) return null;
    return [
      note.id,
      note.updated_at,
      note.title,
      note.content,
      JSON.stringify(note.custom_fields ?? []),
      note.weight,
      note.private_level,
      JSON.stringify(note.note_categories ?? []),
      note.primary_category,
      note.note_form,
      note.completion_progress_expr
    ].join('\u0001');
  },
  () => {
  if (!props.noteId || !currentNote.value || noteKey(currentNote.value.id) !== props.noteId) return;
    const note = noteStore.getNoteById(props.noteId);
    if (!note || note.content === undefined) return;

    currentNote.value = cloneNoteForDetail({
      ...currentNote.value,
      ...note,
      content: note.content || '',
      private_level: note.private_level ?? currentNote.value.private_level ?? 0
    });
  }
);

const refreshCurrentNoteFromServer = async () => {
  if (!props.noteId || isFetchingContent.value) return;
  const requestToken = loadRequestToken;
  const detailed = await noteStore.fetchNoteDetail(props.noteId, { force: true, silent: true });
  if (!detailed || requestToken !== loadRequestToken || props.noteId !== noteKey(detailed.id) || !currentNote.value) return;

  const note = noteStore.getNoteById(props.noteId) || detailed;
  currentNote.value = cloneNoteForDetail({
    ...currentNote.value,
    ...note,
    content: detailed.content || '',
    private_level: detailed.private_level ?? note.private_level ?? currentNote.value.private_level ?? 0
  });
};

const handleVisibilityChange = () => {
  if (document.visibilityState === 'visible') {
    void refreshCurrentNoteFromServer();
  }
};

onMounted(() => {
  window.addEventListener('focus', refreshCurrentNoteFromServer);
  document.addEventListener('visibilitychange', handleVisibilityChange);
});

onBeforeUnmount(() => {
  window.removeEventListener('focus', refreshCurrentNoteFromServer);
  document.removeEventListener('visibilitychange', handleVisibilityChange);
});

const handleSave = async (
  note: NoteNode,
  patch: EditableNotePatch = {},
  expectedFields: EditableNoteExpectedFields = {},
) => {
  const payload = {
    ...(Object.keys(patch).length ? patch : note),
    base_version: Number(note.version || currentNote.value?.version || 1),
    expected_fields: expectedFields,
    mutation_id: createSaveMutationId(),
    client_instance_id: getSaveClientInstanceId(),
  };
  let updatedNote: Awaited<ReturnType<typeof noteStore.updateNote>>;
  try {
    updatedNote = await noteStore.updateNote(note.id, payload, { silent: true, throwOnError: true });
  } catch (error) {
    if (axios.isAxiosError(error) && error.response?.status === 409) {
      const latestNote = await noteStore.fetchNoteDetail(note.id, { force: true, silent: true });
      if (latestNote) {
        return {
          kind: 'conflict' as const,
          latestNote,
          conflictingFields: (error.response.data?.detail?.conflicting_fields || []) as EditableNoteFieldName[],
        };
      }
    }
    throw error;
  }
  if (!updatedNote) throw new Error('保存失败');
  emit('update', noteStore.getNoteById(note.id) || updatedNote);
  return updatedNote;
};

const handleSaveKeepalive = (
  note: NoteNode,
  patch: EditableNotePatch = {},
  expectedFields: EditableNoteExpectedFields = {},
) => {
  const payload = {
    ...(Object.keys(patch).length ? patch : note),
    base_version: Number(note.version || currentNote.value?.version || 1),
    expected_fields: expectedFields,
    mutation_id: createSaveMutationId(),
    client_instance_id: getSaveClientInstanceId(),
  };
  putJsonKeepalive(`/api/notes/${encodeURIComponent(noteKey(note.id))}`, toApiPatch(payload));
};

const handleEditorChange = (note: NoteNode) => {
  currentNote.value = cloneNoteForDetail(note);
  emit('update', note);
};

const handleDraftChange = (note: NoteNode) => {
  currentNote.value = cloneNoteForDetail(note);
  noteStore.applyLocalNoteDraft(note);
};

const categorizeCurrentNote = async () => {
  if (!currentNote.value || aiCategorizing.value) {
    return;
  }

  aiCategorizing.value = true;
  try {
    const result = await noteStore.aiCategorizeNote(currentNote.value.id);
    if (!result) {
      return;
    }

    currentNote.value = cloneNoteForDetail(result.note);
    emit('update', result.note);
    ElMessage.success(result.summary || '已完成 AI 分类');
  } finally {
    aiCategorizing.value = false;
  }
};

const convertToMarkdown = () => {
  if (!currentNote.value) return;
  if (currentNote.value.format_type === 'markdown') return;
  
  ElMessageBox.confirm(
    '转为 Markdown 是实验性功能，可能会丢失部分复杂排版和业务标记。建议在测试文档上使用。转换后未点击保存前不会影响云端数据，若发现排版错误可直接刷新页面恢复。确认转换？',
    '尝试转为 Markdown (Beta)',
    {
      confirmButtonText: '尝试转换',
      cancelButtonText: '取消',
      type: 'warning',
    }
  ).then(() => {
    try {
      const turndownService = new TurndownService({
        headingStyle: 'atx',
        codeBlockStyle: 'fenced',
        br: '<br>'
      });
      
      turndownService.addRule('emptyParagraphs', {
        filter: function (node) {
          return node.nodeName === 'P' && (node.innerHTML.trim() === '<br>' || node.innerHTML.trim() === '');
        },
        replacement: function () {
          return '\n\n<br>\n\n';
        }
      });
      
      turndownService.addRule('preserveBr', {
        filter: ['br'],
        replacement: function () {
          return '<br>\n';
        }
      });

      const mdContent = turndownService.turndown(currentNote.value!.content || '');
      
      const newNote = cloneNoteForDetail({
        ...currentNote.value!,
        content: mdContent,
        format_type: 'markdown'
      });
      
      currentNote.value = newNote;
      emit('update', newNote);
      ElMessage.success('转换成功，请检查内容。如无误可等待自动保存或手动保存');
    } catch (e) {
      ElMessage.error('转换失败');
      console.error(e);
    }
  }).catch(() => {});
};

const openShareDialog = () => {
  if (!currentNote.value) return;
  if (!canManageDocAccess.value) {
    ElMessage.warning('没有权限管理该文档');
    return;
  }
  showAccessDialog.value = true;
};

const deleteCurrentNote = async () => {
  if (!currentNote.value) return;

  try {
    await ElMessageBox.confirm('确定要将这个节点移入回收站吗？', '删除节点', {
      confirmButtonText: '移入回收站',
      cancelButtonText: '取消',
      type: 'warning'
    });

    const noteId = noteKey(currentNote.value.id);
    const deleted = await noteStore.deleteNote(noteId);
    if (!deleted) return;
    currentNote.value = undefined;
    showCopyDialog.value = false;
    showAccessDialog.value = false;
    emit('delete', noteId);
  } catch {
    // Ignore cancel
  }
};

const handleCopySuccess = (newNote: NoteNode) => {
  emit('create', newNote);
};

const handleAccessUpdate = (access: NoteDocResourceAccess) => {
  if (!currentNote.value) return;
  currentNote.value = cloneNoteForDetail({
    ...currentNote.value,
    access,
    can_edit: access.capabilities.can_edit_content
  });
  emit('update', currentNote.value);
};
</script>

<style scoped>
 .note-detail-panel{display:flex;flex:1;flex-direction:column;min-height:0;overflow:hidden}
.graph-link-button{margin-left:10px}
.detail-load-error{display:flex;align-items:center;justify-content:center;gap:12px;padding:32px 12px}
.body-mode-switch{margin-left:0;font-size:12px;padding:4px 6px;height:26px}
.note-detail-panel{background:var(--el-bg-color,#fff)}
.note-detail-panel :deep(.shared-note-editor){padding:10px 12px}
.note-detail-panel :deep(.shared-note-editor.has-workspace-header){padding-top:4px}
.note-detail-panel :deep(.primary-row){gap:4px;flex-wrap:nowrap;align-items:flex-start}
.note-detail-panel :deep(.readonly-title){font-size:16px;line-height:1.5;font-weight:600}
.note-detail-panel :deep(.is-body-reading .editor-header:not(.is-header-external)){display:grid;grid-template-columns:minmax(0,1fr) max-content;gap:0 8px;align-items:start}
.note-detail-panel :deep(.is-body-reading .editor-header > .secondary-row),
.note-detail-panel :deep(.is-body-reading .editor-header > .property-grid),
.note-detail-panel :deep(.is-body-reading .editor-header > .meta-actions-slot),
.note-detail-panel :deep(.is-body-reading .editor-header > .custom-fields-row),
.note-detail-panel :deep(.is-body-reading .editor-header > .history-panel){grid-column:1 / -1}
.note-detail-panel :deep(.is-body-reading .primary-row){min-width:0}
.note-detail-panel :deep(.is-body-reading .editor-actions-row){justify-self:end;min-height:24px}
.note-detail-panel :deep(.document-sheet){padding:4px 0 10px}
.note-detail-panel :deep(.document-sheet .rich-text-document-reader){font-size:13px;line-height:1.6}
</style>
