<template>
  <div class="wb-grid group-header" tabindex="0" @keydown.delete.self="group && emit('delete')">
    <span class="cell">
      <el-checkbox :model-value="selectState === 'all'" :indeterminate="selectState === 'some'" :disabled="!count"
                   @change="(v: unknown) => emit('select', Boolean(v))" />
    </span>
    <span class="cell">
      <SortableOrderHandle v-if="group" :index="position" :total="namedGroupCount" :label="groupOrderLabel(position)"
                           size="xs" title="拖动调整分组顺序" />
    </span>
    <span class="cell title">
      <el-icon class="toggle" @click="emit('toggle')"><ArrowRight v-if="collapsed" /><ArrowDown v-else /></el-icon>
      <el-input v-if="editing" ref="inputRef" v-model="draft" size="small" class="rename-input"
                @keydown.enter.prevent="commitRename" @keydown.esc.prevent="editing = false" @blur="commitRename" />
      <span v-else class="name" :title="group ? '双击改名；选中组头按 Delete 删组' : ''" @click="emit('toggle')"
            @dblclick.stop="startRename">{{ group || '未分组' }}</span>
      <span class="count">（{{ count }}）</span>
      <el-link v-if="selectedOutside" type="primary" :underline="false" class="assign" @click="emit('assign')">
        {{ group ? '放入' : '移出' }}选中 {{ selectedOutside }} 条
      </el-link>
    </span>
    <span class="cell" />
    <span class="cell agent">
      <el-select v-if="group" class="agent-select" :model-value="settings.agent" size="small" clearable :placeholder="GROUP_PLACEHOLDER.agent"
                 @change="(v: unknown) => setField('agent', v)">
        <el-option v-for="c in directAgents" :key="c.value" :label="c.label" :value="c.value"
                   @click="settings.agent === c.value && setField('agent', c.value)" />
      </el-select>
    </span>
    <span class="cell">
      <TriggerModeField v-if="group && hasTrigger" :mode="settings.trigger_mode as string | undefined"
                        :minutes="Number(settings.follow_minutes) || undefined" clearable
                        :choices="options?.direct.trigger_mode ?? []" :placeholder="GROUP_PLACEHOLDER.trigger"
                        @mode="(v) => setField('trigger_mode', v)" @minutes="(v) => setField('follow_minutes', v)" />
    </span>
    <span class="cell rest" />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ArrowDown, ArrowRight } from '@element-plus/icons-vue'
import SortableOrderHandle from '@/components/SortableOrderHandle.vue'
import TriggerModeField from './TriggerModeField.vue'
import type { GroupField, WechatBotGroupSettings, WechatBotOptions } from '@/api/wechatBots'
import { DIRECT_AGENTS, GROUP_PLACEHOLDER, groupOrderLabel } from './layout'

const props = defineProps<{
  group: string
  count: number
  position: number
  namedGroupCount: number
  collapsed: boolean
  settings: WechatBotGroupSettings
  options: WechatBotOptions | null
  /** 组里有适用触发档位的成员（私聊固定全收，不算） */
  hasTrigger: boolean
  selectState: 'none' | 'some' | 'all'
  /** 选中了、但不在本组的条数（可批量放入） */
  selectedOutside: number
}>()

const emit = defineEmits<{
  toggle: []
  select: [checked: boolean]
  assign: []
  rename: [name: string]
  delete: []
  setting: [field: GroupField, value: string | number | null]
}>()

const directAgents = computed(() => DIRECT_AGENTS.filter((c) => props.options?.direct.agent.includes(c.value)))

const editing = ref(false)
const draft = ref('')
const inputRef = ref<{ focus: () => void; select: () => void } | null>(null)

async function startRename() {
  if (!props.group) return
  draft.value = props.group
  editing.value = true
  await nextTick()
  inputRef.value?.focus()
  inputRef.value?.select()
}

function commitRename() {
  if (!editing.value) return
  editing.value = false
  const name = draft.value.trim()
  if (name && name !== props.group) emit('rename', name)
}

function setField(field: GroupField, value: unknown) {
  emit('setting', field, value === '' || value === undefined ? null : (value as string | number | null))
}
</script>

<style scoped>
.group-header {
  background: var(--el-fill-color-light);
  font-weight: 600;
  outline: none;
}

.group-header:focus-visible {
  box-shadow: inset 0 0 0 1px var(--el-color-primary);
}

.title {
  grid-column: span 4;
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.toggle,
.name {
  cursor: pointer;
}

.name {
  overflow: hidden;
  text-overflow: ellipsis;
}

.count {
  color: var(--el-text-color-secondary);
  font-weight: normal;
}

.assign {
  margin-left: 8px;
  font-weight: normal;
}

.rename-input {
  width: 160px;
}

.agent {
  display: flex;
  gap: 4px;
}

.agent-select {
  width: var(--wb-agent-w);
}

.location-select {
  width: var(--wb-location-w);
}

.remote {
  color: var(--el-text-color-placeholder);
  font-weight: normal;
}

.trigger {
  width: var(--wb-trigger-w);
}

.cell > :deep(.el-input-number) {
  width: 84px;
}

.rest {
  grid-column: span 1;
}
</style>
