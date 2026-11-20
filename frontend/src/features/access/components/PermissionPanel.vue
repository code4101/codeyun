<script setup lang="ts">
import AccessMembersField, { type AccessCandidate, type AccessMember } from './AccessMembersField.vue'

/** Sharing grouped by function: one row per function (查看、编辑…) listing the members that
 * have it. Members inherited from a parent (e.g. a graph referencing the document) are dashed;
 * removing one only affects this resource. Owners of the draft decide what add/remove mean. */
export type PermissionFunctionRow = { id: string; label: string; description: string; members: AccessMember[]; shared: AccessCandidate[]; placeholder?: string }

defineProps<{ rows: PermissionFunctionRow[]; disabled?: boolean }>()
const emit = defineEmits<{ add: [row: string, value: AccessCandidate]; remove: [row: string, key: string] }>()
</script>

<template>
  <div class="permission-panel">
    <div v-for="row in rows" :key="row.id" class="permission-function">
      <div class="permission-function-head"><strong>{{ row.label }}</strong><span>{{ row.description }}</span></div>
      <AccessMembersField :members="row.members" :shared="row.shared" :placeholder="row.placeholder" :disabled="disabled" @add="emit('add', row.id, $event)" @remove="emit('remove', row.id, $event)" />
    </div>
    <slot />
  </div>
</template>

<style scoped>
.permission-panel { display: grid; gap: 16px; }
.permission-function { display: grid; gap: 6px; }
.permission-function-head { display: flex; align-items: baseline; gap: 10px; color: var(--el-text-color-primary, #2f3a4a); font-size: 14px; }
.permission-function-head span { color: var(--el-text-color-secondary, #8a95a5); font-size: 12px; }
</style>
