<template>
  <div class="wb-grid group-header" tabindex="0" @keydown.delete.self="group && emit('delete')">
    <span class="cell">
      <el-checkbox :model-value="enabledState === 'all'" :indeterminate="enabledState === 'some'" :disabled="!count"
                   title="统一启停组内聊天" @change="(v: unknown) => emit('enable', Boolean(v))" />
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
    </span>
    <span class="cell">
      <el-select v-if="group" class="location-select" :model-value="groupPeer" size="small" clearable
                 :placeholder="GROUP_PLACEHOLDER.location"
                 @change="(v: unknown) => v ? emit('setting', 'peer', v === LOCAL_PEER ? '' : String(v)) : setField('peer', null)">
        <el-option label="本机" :value="LOCAL_PEER" />
        <el-option v-for="p in options?.direct.peer ?? []" :key="p.value" :label="p.label" :value="p.value" />
      </el-select>
    </span>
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
import { DIRECT_AGENTS, GROUP_PLACEHOLDER, LOCAL_PEER, groupOrderLabel } from './layout'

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
  /** 组内启用情况 */
  enabledState: 'none' | 'some' | 'all'
}>()

const emit = defineEmits<{
  toggle: []
  enable: [enabled: boolean]
  rename: [name: string]
  delete: []
  setting: [field: GroupField, value: string | number | null]
}>()

const groupPeer = computed(() => (props.settings.peer === '' ? LOCAL_PEER : props.settings.peer))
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
  grid-column: span 2;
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
  grid-column: span 2;
}
</style>
