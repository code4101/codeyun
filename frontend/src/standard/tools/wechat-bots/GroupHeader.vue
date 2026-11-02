<template>
  <div class="wb-grid group-header" tabindex="0" @keydown.delete.self="group && emit('delete')">
    <span class="cell">
      <el-checkbox :model-value="selectState === 'all'" :indeterminate="selectState === 'some'" :disabled="!count"
                   @change="(v: unknown) => emit('select', Boolean(v))" />
    </span>
    <span class="cell">
      <SortableOrderHandle v-if="group" :index="position" :total="namedGroupCount" size="xs" title="拖动调整分组顺序" />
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
    <span class="cell">
      <template v-if="group && hasLegacy">
        <el-tooltip v-if="parts.pilot" placement="top" :content="PILOT_HELP" :show-after="150">
          <el-tag size="small" type="info">{{ pilotLabel(parts.pilot) }}</el-tag>
        </el-tooltip>
        <el-select v-else class="location-select" :model-value="parts.location ?? undefined" size="small" clearable
                   :placeholder="GROUP_PLACEHOLDER.location" @change="(v: Location | '' | undefined) => setLocation(v)">
          <el-option v-for="c in locations" :key="c.value" :label="c.label" :value="c.value" />
        </el-select>
      </template>
    </span>
    <span class="cell agent">
      <template v-if="group">
        <el-select v-if="hasDirect" class="agent-select" :model-value="settings.agent" size="small" clearable :placeholder="GROUP_PLACEHOLDER.agent"
                   @change="(v: unknown) => setField('agent', v)">
          <el-option v-for="c in directAgents" :key="c.value" :label="c.label" :value="c.value" />
        </el-select>
        <template v-if="hasLegacy && !parts.pilot">
          <span v-if="parts.location && parts.location !== 'local'" class="remote">{{ REMOTE_AGENT_TEXT }}</span>
          <el-select v-else class="agent-select" :model-value="parts.agent ?? undefined" size="small" clearable
                     :placeholder="GROUP_PLACEHOLDER.agent" @change="(v: unknown) => setField('processor', v ? joinProcessor('local', String(v)) : null)">
            <el-option v-for="c in localAgents" :key="c.value" :label="c.label" :value="c.value" />
          </el-select>
        </template>
      </template>
    </span>
    <span class="cell">
      <el-select v-if="group && hasTrigger" class="trigger" :model-value="settings.trigger_mode" size="small" clearable
                 :placeholder="GROUP_PLACEHOLDER.trigger" @change="(v: unknown) => setField('trigger_mode', v)">
        <el-option v-for="w in options?.direct.trigger_mode ?? []" :key="w.value" :label="w.label" :value="w.value" />
      </el-select>
    </span>
    <span class="cell">
      <el-input-number v-if="group && hasTrigger && settings.trigger_mode === 'follow'"
                       :model-value="Number(settings.follow_minutes) || undefined" :min="1" :max="1440" size="small"
                       controls-position="right" placeholder="分钟"
                       @change="(v: number | undefined) => setField('follow_minutes', v ?? null)" />
    </span>
    <span class="cell rest" />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ArrowDown, ArrowRight } from '@element-plus/icons-vue'
import SortableOrderHandle from '@/components/SortableOrderHandle.vue'
import type { GroupField, WechatBotGroupSettings, WechatBotOptions } from '@/api/wechatBots'
import {
  DIRECT_AGENTS, GROUP_PLACEHOLDER, PILOT_HELP, REMOTE_AGENT_TEXT, joinProcessor, localAgentChoices, locationChoices, pilotLabel, splitProcessor,
  type Location,
} from './layout'

const props = defineProps<{
  group: string
  count: number
  position: number
  namedGroupCount: number
  collapsed: boolean
  settings: WechatBotGroupSettings
  options: WechatBotOptions | null
  hasDirect: boolean
  hasLegacy: boolean
  /** 组里有跟组档位的成员（直连私聊固定全收，不算） */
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

const parts = computed(() => splitProcessor(props.settings.processor == null ? null : String(props.settings.processor)))
const allowedProcessors = computed(() => props.options?.legacy.processor ?? [])
const locations = computed(() => locationChoices(allowedProcessors.value))
const localAgents = computed(() => localAgentChoices(allowedProcessors.value))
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

/** 清空即取消组设置；切到本机时保留已选智能体。 */
function setLocation(location: Location | '' | undefined) {
  setField('processor', location ? joinProcessor(location, parts.value.agent) : null)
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
  grid-column: span 3;
}
</style>
