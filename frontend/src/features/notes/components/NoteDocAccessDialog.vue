<template>
  <el-dialog
    v-model="dialogVisible"
    :title="accessDialogTitle"
    width="520px"
    append-to-body
    class="note-doc-access-dialog"
  >
    <div v-loading="accessDialogLoading" class="resource-access-body">
      <PermissionPanel :rows="functionRows" @add="addMember" @remove="removeMember" />
      <p v-if="hasInherited" class="resource-access-note">虚线成员继承自引用本文档的图，在这里去掉只影响本文档。</p>
      <slot />
    </div>

    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="accessDialogSaving" @click="saveAccessDialog">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import type { AccessCandidate, AccessMember } from '../../access/components/AccessMembersField.vue';
import PermissionPanel, { type PermissionFunctionRow } from '../../access/components/PermissionPanel.vue';
import {
  type NoteDocAccessSubjectType,
  fetchNoteDocAccess,
  type NoteDocInheritedGrantItem,
  type NoteDocResourceAccessGrantItem,
  type NoteDocResourceAccessGrantUpdate,
  type NoteDocResourceAccess,
  type NoteDocResourceAccessResponse,
  type NoteNode,
  noteKey,
  updateNoteDocAccess,
} from '@/api/notes';

type OwnRole = 'deny' | 'viewer' | 'editor' | 'manager';
/** One subject's grants: its own role (saved here) over the role lent by referencing graphs.
 * Roles stack the functions: viewer = 查看, editor = 编辑（含查看）, manager = 可管理. */
type AccessSubjectDraft = {
  key: string;
  subjectType: NoteDocAccessSubjectType;
  username: string;
  label: string;
  subjectUserId?: number | null;
  own: OwnRole | null;
  inherited: 'viewer' | 'editor' | null;
  graphs: string[];
};

const props = defineProps<{
  modelValue: boolean;
  noteRef?: string | null;
  title?: string | null;
  note?: NoteNode | null;
}>();

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void;
  (e: 'update:access', value: NoteDocResourceAccess): void;
}>();

const accessDialogLoading = ref(false);
const accessDialogSaving = ref(false);
const subjects = ref<AccessSubjectDraft[]>([]);

const dialogVisible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
});

const accessDialogTitle = computed(() => `设置权限：${props.title || props.note?.title || '文档'}`);

const SIGNED_IN: AccessCandidate = { key: 'authenticated', label: '注册用户' };
const GUEST: AccessCandidate = { key: 'anonymous', label: '游客' };
const effective = (item: AccessSubjectDraft) => item.own ?? item.inherited ?? '';
const canView = (item: AccessSubjectDraft) => ['viewer', 'editor', 'manager'].includes(effective(item));
const canEdit = (item: AccessSubjectDraft) => ['editor', 'manager'].includes(effective(item));
const isDenied = (item: AccessSubjectDraft) => item.own === 'deny' && item.subjectType === 'user';
const member = (item: AccessSubjectDraft, hint = ''): AccessMember => {
  const inherited = item.own === null;
  return { key: item.key, label: item.label, inherited, hint: (inherited ? `继承自图：${item.graphs.join('、')}` : hint) || undefined };
};
const functionRows = computed((): PermissionFunctionRow[] => [
  { id: 'view', label: '查看', description: '可以打开和阅读', shared: [SIGNED_IN, GUEST],
    members: subjects.value.filter(canView).map((item) => member(item, canEdit(item) ? '含于编辑' : '')) },
  { id: 'edit', label: '编辑', description: '可以修改正文（含查看）', shared: [SIGNED_IN],
    members: subjects.value.filter(canEdit).map((item) => member(item, item.own === 'manager' ? '可管理' : '')) },
  ...(subjects.value.some(isDenied) ? [{ id: 'deny', label: '禁止访问', description: '即使属于注册用户、游客或继承自图也不能打开',
    shared: [], placeholder: '添加禁止', members: subjects.value.filter(isDenied).map((item) => member(item)) }] : []),
]);
const hasInherited = computed(() => subjects.value.some((item) => item.inherited && item.own === null));

const getDocRouteRef = (note: Pick<NoteNode, 'id' | 'numeric_id'>) => (
  note.numeric_id && note.numeric_id > 0 ? String(note.numeric_id) : noteKey(note.id)
);

const resolvedNoteRef = computed(() => {
  const explicitRef = String(props.noteRef || '').trim();
  if (explicitRef) return explicitRef;
  return props.note ? getDocRouteRef(props.note) : '';
});

function subjectLabel(grant: Pick<NoteDocResourceAccessGrantItem, 'subject_type' | 'username' | 'nickname'>) {
  if (grant.subject_type === 'anonymous') return GUEST.label;
  if (grant.subject_type === 'authenticated') return SIGNED_IN.label;
  return grant.nickname ? `${grant.nickname}（${grant.username}）` : grant.username;
}

function subjectDraft(grant: NoteDocResourceAccessGrantItem | NoteDocInheritedGrantItem): AccessSubjectDraft {
  return {
    key: grant.subject_key, subjectType: grant.subject_type, username: grant.username, label: subjectLabel(grant),
    subjectUserId: grant.subject_user_id ?? null, own: null, inherited: null, graphs: [],
  };
}

function normalizeAccessDialog(detail: NoteDocResourceAccessResponse) {
  const drafts = new Map<string, AccessSubjectDraft>();
  for (const grant of detail.inherited_grants ?? []) {
    drafts.set(grant.subject_key, { ...subjectDraft(grant), inherited: grant.role, graphs: grant.graphs.map((graph) => graph.title || `#${graph.id}`) });
  }
  for (const grant of detail.grants) {
    const draft = drafts.get(grant.subject_key) ?? subjectDraft(grant);
    draft.own = grant.role;
    drafts.set(grant.subject_key, draft);
  }
  subjects.value = [...drafts.values()];
}

function draftFor(candidate: AccessCandidate): AccessSubjectDraft {
  const existing = subjects.value.find((item) => item.key === candidate.key);
  if (existing) return existing;
  const draft: AccessSubjectDraft = {
    key: candidate.key,
    subjectType: candidate.key === 'anonymous' || candidate.key === 'authenticated' ? candidate.key : 'user',
    username: candidate.username ?? '',
    label: candidate.label,
    subjectUserId: candidate.userId ?? null,
    own: null, inherited: null, graphs: [],
  };
  subjects.value = [...subjects.value, draft];
  return draft;
}

// 编辑含查看: adding 编辑 adds 查看, removing 查看 removes 编辑. Removing an inherited member
// stores an own override, so it only affects this document.
function addMember(row: string, candidate: AccessCandidate) {
  const draft = draftFor(candidate);
  if (row === 'deny') {
    if (draft.subjectType === 'user') draft.own = 'deny';
  } else if (row === 'edit') {
    draft.own = draft.own === 'manager' ? 'manager' : 'editor';
  } else if (!canView(draft)) {
    draft.own = 'viewer';
  }
}

function removeMember(row: string, key: string) {
  const draft = subjects.value.find((item) => item.key === key);
  if (!draft) return;
  if (row === 'deny') draft.own = null;
  if (row === 'view') draft.own = draft.inherited ? 'deny' : null;
  if (row === 'edit') draft.own = draft.inherited === 'viewer' ? null : 'viewer';
  subjects.value = subjects.value.filter((item) => item.own || item.inherited);
}

async function loadAccessDialog() {
  const noteRef = resolvedNoteRef.value;
  if (!noteRef) {
    dialogVisible.value = false;
    return;
  }

  accessDialogLoading.value = true;
  subjects.value = [];
  try {
    normalizeAccessDialog(await fetchNoteDocAccess(noteRef));
  } catch (error) {
    console.warn('Failed to load doc access grants:', error);
    dialogVisible.value = false;
    ElMessage.error('读取设置权限失败');
  } finally {
    accessDialogLoading.value = false;
  }
}

function buildAccessGrantUpdates(): NoteDocResourceAccessGrantUpdate[] {
  return subjects.value.flatMap((item): NoteDocResourceAccessGrantUpdate[] => {
    const role = item.own;
    if (!role) return [];
    if (item.subjectType !== 'user') return [{ subject_type: item.subjectType, role }];
    return [{ subject_type: 'user', username: item.username || undefined, subject_user_id: item.subjectUserId ?? null, role }];
  });
}

async function saveAccessDialog() {
  const noteRef = resolvedNoteRef.value;
  if (!noteRef) return;

  accessDialogSaving.value = true;
  try {
    const detail = await updateNoteDocAccess(noteRef, buildAccessGrantUpdates());
    normalizeAccessDialog(detail);
    emit('update:access', detail.access);
    ElMessage.success('权限设置已保存');
    dialogVisible.value = false;
  } catch (error) {
    console.warn('Failed to save doc access grants:', error);
    ElMessage.error('保存权限设置失败，请检查用户名');
  } finally {
    accessDialogSaving.value = false;
  }
}

watch(() => props.modelValue, (visible) => {
  if (visible) {
    void loadAccessDialog();
  }
});
</script>

<style scoped>
.resource-access-body {
  min-height: 180px;
  display: grid;
  gap: 16px;
}

.resource-access-note {
  margin: 0;
  color: #8a95a5;
  font-size: 12px;
}
</style>
