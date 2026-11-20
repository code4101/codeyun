<script setup lang="ts">
import { ref } from 'vue'
import { fetchAccountUserOptions } from '@/api/accountUsers'

/** One function row's members as removable tags plus a picker. Shared subjects
 * (注册用户、游客) are listed first in the picker, then matching accounts.
 * Inherited members (from a parent resource) are dashed and pale. */
export type AccessMember = { key: string; label: string; hint?: string; fixed?: boolean; inherited?: boolean }
export type AccessCandidate = { key: string; label: string; username?: string; userId?: number }

const props = defineProps<{ members: AccessMember[]; shared: AccessCandidate[]; placeholder?: string; disabled?: boolean }>()
const emit = defineEmits<{ add: [value: AccessCandidate]; remove: [key: string] }>()

const options = ref<AccessCandidate[]>([])
const loading = ref(false)
const picked = ref('')
let request = 0
async function search(query: string) {
  const current = ++request
  const taken = new Set(props.members.map(member => member.key))
  const shared = props.shared.filter(item => !taken.has(item.key) && (!query || item.label.includes(query)))
  options.value = shared
  loading.value = true
  try {
    const { users } = await fetchAccountUserOptions(query.trim())
    if (current !== request) return
    options.value = [...shared, ...users.filter(user => !taken.has(`user:${user.id}`)).map(user => ({
      key: `user:${user.id}`, label: user.nickname ? `${user.nickname}（${user.username}）` : user.username, username: user.username, userId: user.id }))]
  } catch { /* Shared subjects stay selectable. */ } finally { if (current === request) loading.value = false }
}
function choose(key: string) {
  const option = options.value.find(item => item.key === key)
  picked.value = ''
  if (option) emit('add', option)
}
</script>

<template>
  <div class="access-members">
    <el-tag v-for="member in members" :key="member.key" :closable="!member.fixed && !disabled" :title="member.hint" disable-transitions class="access-member" :class="{ inherited: member.inherited }" @close="emit('remove', member.key)">
      {{ member.label }}<small v-if="member.hint" class="access-member-hint">{{ member.hint }}</small>
    </el-tag>
    <el-select :model-value="picked" filterable remote :remote-method="search" :loading="loading" :placeholder="placeholder || '添加成员'" :disabled="disabled" size="small" class="access-member-picker" @visible-change="(open: boolean) => open && search('')" @update:model-value="choose">
      <el-option v-for="option in options" :key="option.key" :value="option.key" :label="option.label" />
    </el-select>
  </div>
</template>

<style scoped>
.access-members { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-height: 32px; padding: 4px 6px; border: 1px solid var(--el-border-color, #dcdfe6); border-radius: 6px; }
.access-member-hint { margin-left: 4px; opacity: .7; }
.access-member.inherited { border-style: dashed; background: transparent; opacity: .7; }
.access-member-picker { width: 140px; }
.access-member-picker :deep(.el-select__wrapper) { box-shadow: none; padding: 0 4px; }
</style>
