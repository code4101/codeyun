<template>
  <div class="wb-grid chat-row" :class="{ disabled: !row.values.enabled }">
    <span class="cell"><el-checkbox :model-value="selected" @change="(v: unknown) => emit('select', Boolean(v))" /></span>
    <span class="cell">
      <SortableOrderHandle :index="indexInGroup" :total="Math.max(groupSize, 10)" size="xs" title="拖动排序；拖到别的组即换组" />
    </span>
    <span class="cell clip" :title="row.name">{{ row.name }}</span>
    <span class="cell">{{ row.chat_type }}</span>
    <span class="cell">{{ row.system }}</span>
    <span class="cell">
      <el-switch :model-value="row.values.enabled" size="small" :disabled="saving"
                 @change="(v: string | number | boolean) => emit('save', 'enabled', Boolean(v))" />
    </span>
    <span class="cell clip" :title="row.status">{{ row.status }}</span>
    <span class="cell field">
      <template v-if="row.kind === 'direct'">本机</template>
      <el-tooltip v-else-if="parts.pilot" placement="top" :content="PILOT_HELP" :show-after="150">
        <el-tag size="small" type="info">{{ pilotLabel(parts.pilot) }}</el-tag>
      </el-tooltip>
      <template v-else>
        <el-select class="location" :model-value="parts.location ?? undefined" size="small" placeholder="" :disabled="saving"
                   @change="(v: Location) => saveProcessor(v, parts.agent)">
          <el-option v-for="c in locations" :key="c.value" :label="c.label" :value="c.value" />
        </el-select>
        <OverrideMark v-if="isOverride('processor')" @follow="emit('follow', 'processor')" />
      </template>
    </span>
    <span class="cell field">
      <template v-if="row.kind === 'direct'">
        <el-select class="agent" :model-value="row.values.agent" size="small" placeholder="" :disabled="saving"
                   @change="(v: string) => emit('save', 'agent', v)">
          <el-option v-for="c in directAgents" :key="c.value" :label="c.label" :value="c.value" />
        </el-select>
        <OverrideMark v-if="isOverride('agent')" @follow="emit('follow', 'agent')" />
      </template>
      <el-select v-else-if="parts.location === 'local'" class="agent" :model-value="parts.agent ?? undefined" size="small"
                 placeholder="" :disabled="saving" @change="(v: string) => saveProcessor('local', v)">
        <el-option v-for="c in localAgents" :key="c.value" :label="c.label" :value="c.value" />
      </el-select>
      <span v-else-if="parts.location" class="remote">{{ REMOTE_AGENT_TEXT }}</span>
    </span>
    <span class="cell field">
      <el-select class="trigger" :model-value="row.values.trigger_mode" size="small" placeholder="" :disabled="saving"
                 @change="(v: string) => emit('save', 'trigger_mode', v)">
        <el-option v-for="w in options?.[row.kind]?.trigger_mode ?? []" :key="w.value" :label="w.label" :value="w.value" />
      </el-select>
      <OverrideMark v-if="isOverride('trigger_mode')" @follow="emit('follow', 'trigger_mode')" />
    </span>
    <span class="cell field">
      <template v-if="row.values.trigger_mode === 'follow'">
        <el-input-number :model-value="row.values.follow_minutes" :min="1" :max="1440" size="small"
                         controls-position="right" :disabled="saving"
                         @change="(v: number | undefined) => v && emit('save', 'follow_minutes', v)" />
        <OverrideMark v-if="isOverride('follow_minutes')" @follow="emit('follow', 'follow_minutes')" />
      </template>
    </span>
    <span class="cell">
      <el-input v-if="row.kind === 'direct'" v-model="cwd" class="cwd" size="small" :title="row.values.cwd" :disabled="saving"
                @change="(v: string) => emit('save', 'cwd', v)" />
    </span>
    <span class="cell">{{ row.last_message_at }}</span>
    <span class="cell">{{ row.last_reply_at }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import SortableOrderHandle from '@/components/SortableOrderHandle.vue'
import OverrideMark from './OverrideMark.vue'
import type { GroupField, WechatBotOptions, WechatBotRow } from '@/api/wechatBots'
import {
  DIRECT_AGENTS, PILOT_HELP, REMOTE_AGENT_TEXT, joinProcessor, localAgentChoices, locationChoices, pilotLabel, splitProcessor,
  type Location,
} from './layout'

const props = defineProps<{
  row: WechatBotRow
  indexInGroup: number
  groupSize: number
  options: WechatBotOptions | null
  saving: boolean
  selected: boolean
}>()

const emit = defineEmits<{
  select: [checked: boolean]
  save: [field: string, value: unknown]
  follow: [field: GroupField]
}>()

const parts = computed(() => splitProcessor(props.row.values.processor))
const allowedProcessors = computed(() => props.options?.legacy.processor ?? [])
const locations = computed(() => locationChoices(allowedProcessors.value))
const localAgents = computed(() => localAgentChoices(allowedProcessors.value))
const directAgents = computed(() => DIRECT_AGENTS.filter((c) => props.options?.direct.agent.includes(c.value)))
const cwd = ref(props.row.values.cwd ?? '')
watch(() => props.row.values.cwd, (v) => { cwd.value = v ?? '' })

function saveProcessor(location: Location, agent: string | null) {
  const value = joinProcessor(location, agent)
  if (value !== props.row.values.processor) emit('save', 'processor', value)
}

function isOverride(field: GroupField): boolean {
  return (props.row.overrides ?? []).includes(field)
}
</script>

<style scoped>
.chat-row.disabled {
  color: var(--el-text-color-secondary);
}

.clip {
  max-width: 20em;
  overflow: hidden;
  text-overflow: ellipsis;
}

.field {
  display: flex;
  align-items: center;
  gap: 2px;
}

.agent {
  width: var(--wb-agent-w);
}

.location {
  width: var(--wb-location-w);
}

.remote {
  color: var(--el-text-color-placeholder);
}

.trigger {
  width: var(--wb-trigger-w);
}

.cwd {
  width: var(--wb-cwd-w);
}

.cell > :deep(.el-input-number) {
  width: 84px;
}
</style>
