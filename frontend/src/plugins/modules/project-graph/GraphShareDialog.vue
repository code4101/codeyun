<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import PermissionPanel, { type PermissionFunctionRow } from '@/features/access/components/PermissionPanel.vue'
import type { AccessCandidate } from '@/features/access/components/AccessMembersField.vue'
import type { GraphAccess, GraphAccessGrant, GraphAccessRole, createGraphLibrary } from './storage'
/** Graph sharing grouped by function (查看 / 编辑含查看), applied immediately. The graph lends
 * these grants to the documents its nodes reference; a document can override them. */
const props = defineProps<{ documentId: string; title: string; library: ReturnType<typeof createGraphLibrary> }>()
const emit = defineEmits<{ close: [] }>()
const access = ref<GraphAccess>(), busy = ref(false), error = ref(''), copied = ref(false)
const SIGNED_IN: AccessCandidate = { key: 'authenticated', label: '注册用户' }
async function run(action: () => Promise<void>) {
  busy.value = true; error.value = ''
  try { await action() } catch (reason) { error.value = reason instanceof Error ? reason.message : String(reason) }
  finally { busy.value = false }
}
const keyOf = (grant: GraphAccessGrant) => grant.subject === 'authenticated' ? SIGNED_IN.key : `user:${grant.userId}`
const labelOf = (grant: GraphAccessGrant) => grant.subject === 'authenticated' ? SIGNED_IN.label : grant.nickname ? `${grant.nickname}（${grant.username}）` : grant.username
const granted = (roles: GraphAccessRole[]) => (access.value?.grants ?? []).filter(grant => roles.includes(grant.role)).map(grant => ({ key: keyOf(grant), label: labelOf(grant) }))
const rows = computed((): PermissionFunctionRow[] => [
  { id: 'view', label: '查看', description: '可以打开图和其中的节点文档', shared: [SIGNED_IN], members: granted(['viewer', 'editor']) },
  { id: 'edit', label: '编辑', description: '可以修改图和节点文档（含查看）', shared: [SIGNED_IN], members: granted(['editor']) },
])
function subjectOf(key: string, userId?: number) {
  return key === SIGNED_IN.key ? { subject: 'authenticated' as const } : { subject: 'user' as const, userId: userId ?? Number(key.slice(5)) }
}
function update(key: string, role: GraphAccessRole | 'none', userId?: number) {
  return run(async () => { access.value = await props.library.setAccess(props.documentId, { ...subjectOf(key, userId), role }) })
}
const roleOf = (key: string) => access.value?.grants.find(grant => keyOf(grant) === key)?.role
// 编辑含查看: adding 编辑 also grants 查看; removing 查看 removes both.
function add(row: string, candidate: AccessCandidate) {
  if (row === 'edit') void update(candidate.key, 'editor', candidate.userId)
  else if (roleOf(candidate.key) !== 'editor') void update(candidate.key, 'viewer', candidate.userId)
}
function remove(row: string, key: string) { void update(key, row === 'edit' ? 'viewer' : 'none') }
async function copyLink() {
  await run(async () => {
    const url = new URL(location.href); url.searchParams.set('doc', props.documentId)
    await navigator.clipboard.writeText(url.href); copied.value = true
  })
}
onMounted(() => run(async () => { access.value = await props.library.getAccess(props.documentId) }))
</script>
<template>
  <el-dialog :model-value="true" :title="`分享：${title}`" width="520px" @close="emit('close')">
    <p v-if="access" class="owner">所有者：{{ access.owner.nickname || access.owner.username }}。图中节点引用的文档默认继承这里的权限。</p>
    <PermissionPanel :rows="rows" :disabled="busy || !access" @add="add" @remove="remove" />
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <template #footer><el-button :disabled="busy" @click="copyLink">{{ copied ? '链接已复制' : '复制文件链接' }}</el-button><el-button @click="emit('close')">关闭</el-button></template>
  </el-dialog>
</template>
<style scoped>
.owner{margin:0 0 14px;color:var(--el-text-color-secondary);font-size:13px}.error{color:var(--el-color-danger)}
</style>
