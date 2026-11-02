<template>
  <el-dialog
    v-model="dialogVisible"
    :title="accessDialogTitle"
    width="520px"
    append-to-body
    class="note-doc-access-dialog"
  >
    <div v-loading="accessDialogLoading" class="resource-access-body">
      <div v-for="row in functionRows" :key="row.id" class="resource-access-function">
        <div class="resource-access-function-head"><strong>{{ row.label }}</strong><span>{{ row.description }}</span></div>
        <AccessMembersField :members="row.members" :shared="row.shared" @add="addMember(row.id, $event)" @remove="removeMember(row.id, $event)" />
      </div>
      <div v-if="denied.length" class="resource-access-function">
        <div class="resource-access-function-head"><strong>禁止访问</strong><span>即使属于注册用户或游客也不能打开</span></div>
        <AccessMembersField :members="denied" :shared="[]" placeholder="添加禁止" @add="addDenied" @remove="removeMember('deny', $event)" />
      </div>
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
import AccessMembersField, { type AccessCandidate, type AccessMember } from './AccessMembersField.vue';
import {
  type NoteDocAccessSubjectType,
  fetchNoteDocAccess,
  type NoteDocResourceAccessGrantItem,
  type NoteDocResourceAccessGrantUpdate,
  type NoteDocResourceAccess,
  type NoteDocResourceRole,
  type NoteNode,
  noteKey,
  updateNoteDocAccess,
} from '@/api/notes';

/** One subject's functions. Stored as a single role (编辑含查看): view → viewer, edit → editor;
 * an existing "manager" or "deny" grant is kept as is unless removed here. */
type AccessSubjectDraft = {
  key: string;
  subjectType: NoteDocAccessSubjectType;
  username: string;
  label: string;
  subjectUserId?: number | null;
  view: boolean;
  edit: boolean;
  manager: boolean;
  deny: boolean;
};
type FunctionId = 'view' | 'edit' | 'deny';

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
const member = (subject: AccessSubjectDraft, hint = ''): AccessMember => ({ key: subject.key, label: subject.label, hint: hint || undefined });
const functionRows = computed(() => [
  { id: 'view' as const, label: '查看', description: '可以打开和阅读', shared: [SIGNED_IN, GUEST],
    members: subjects.value.filter((item) => item.view).map((item) => member(item, item.edit ? '含于编辑' : '')) },
  { id: 'edit' as const, label: '编辑', description: '可以修改正文（含查看）', shared: [SIGNED_IN],
    members: subjects.value.filter((item) => item.edit).map((item) => member(item, item.manager ? '可管理' : '')) },
]);
const denied = computed(() => subjects.value.filter((item) => item.deny).map((item) => member(item)));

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

function normalizeAccessDialogFromGrants(grants: NoteDocResourceAccessGrantItem[]) {
  subjects.value = grants.map((grant) => ({
    key: grant.subject_key,
    subjectType: grant.subject_type,
    username: grant.username,
    label: subjectLabel(grant),
    subjectUserId: grant.subject_user_id ?? null,
    view: grant.role !== 'deny',
    edit: grant.role === 'editor' || grant.role === 'manager',
    manager: grant.role === 'manager',
    deny: grant.role === 'deny',
  }));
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
    view: false, edit: false, manager: false, deny: false,
  };
  subjects.value = [...subjects.value, draft];
  return draft;
}

// 编辑含查看: adding 编辑 adds 查看, removing 查看 removes 编辑; either clears a deny.
function addMember(row: FunctionId, candidate: AccessCandidate) {
  const draft = draftFor(candidate);
  draft.deny = false;
  draft.view = true;
  if (row === 'edit') draft.edit = true;
}

function addDenied(candidate: AccessCandidate) {
  if (!candidate.key.startsWith('user:')) return;
  Object.assign(draftFor(candidate), { view: false, edit: false, manager: false, deny: true });
}

function removeMember(row: FunctionId, key: string) {
  const draft = subjects.value.find((item) => item.key === key);
  if (!draft) return;
  if (row === 'deny') draft.deny = false;
  if (row === 'view') Object.assign(draft, { view: false, edit: false, manager: false });
  if (row === 'edit') Object.assign(draft, { edit: false, manager: false });
  subjects.value = subjects.value.filter((item) => item.view || item.deny);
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
    const detail = await fetchNoteDocAccess(noteRef);
    normalizeAccessDialogFromGrants(detail.grants);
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
    const role = item.deny ? 'deny' : item.manager ? 'manager' : item.edit ? 'editor' : item.view ? 'viewer' : null;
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
    normalizeAccessDialogFromGrants(detail.grants);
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

.resource-access-function {
  display: grid;
  gap: 6px;
}

.resource-access-function-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  color: #2f3a4a;
  font-size: 14px;
}

.resource-access-function-head span {
  color: #8a95a5;
  font-size: 12px;
}
</style>
