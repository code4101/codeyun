<template>
  <div class="wb-grid chat-row" :class="{ disabled: !row.values.enabled }">
    <span class="cell">
      <el-checkbox :model-value="row.values.enabled" :disabled="saving" title="启用"
                   @change="(v: unknown) => emit('save', 'enabled', Boolean(v))" />
    </span>
    <span class="cell">
      <SortableOrderHandle class="row-order" :index="indexInGroup" :total="groupSize" :pad="false" size="xs" title="拖动排序；拖到别的组即换组" />
    </span>
    <span class="cell clip" :title="row.name">{{ row.name }}</span>
    <span class="cell">{{ row.chat_type }}</span>
    <span v-if="row.values.agent === 'dot'" class="cell" title="共享你的 Dot；当前支持文字消息">Dot</span>
    <span v-else class="cell field">
      <el-select class="location" :model-value="row.values.peer || LOCAL_PEER" size="small" :disabled="saving"
                 @change="(v: string) => emit('save', 'peer', v === LOCAL_PEER ? '' : v)">
        <el-option label="本机" :value="LOCAL_PEER" />
        <el-option v-for="p in options?.direct.peer ?? []" :key="p.value" :label="p.label" :value="p.value" />
      </el-select>
    </span>
    <span class="cell field">
      <el-select class="agent" :model-value="row.values.agent" size="small" :disabled="saving"
                 @change="(v: string) => emit('save', 'agent', v)">
        <el-option v-for="c in directAgents" :key="c.value" :label="c.label" :value="c.value" />
      </el-select>
    </span>
    <span class="cell field">
      <TriggerModeField :mode="row.values.trigger_mode" :minutes="row.values.follow_minutes"
                        :choices="options?.[row.kind]?.trigger_mode ?? []" :disabled="saving"
                        @mode="(v) => v && emit('save', 'trigger_mode', v)"
                        @minutes="(v) => emit('save', 'follow_minutes', v)" />
    </span>
    <span class="cell">
      <el-popover v-model:visible="cwdOpen" trigger="click" placement="bottom-end" width="max-content"
                  @show="cwd = row.values.cwd ?? ''">
        <template #reference>
          <el-button class="cwd-button" text size="small" :title="row.values.peer ? '转交设备在它自己的工作目录处理' : row.values.cwd" :disabled="saving || Boolean(row.values.peer)">
            {{ row.values.peer ? '对方默认' : directoryLabel(row.values.cwd ?? '') }}
          </el-button>
        </template>
        <label class="cwd-label">完整工作目录</label>
        <div class="cwd-config">
          <el-input v-model="cwd" size="small" :disabled="saving" @keydown.enter.prevent="saveCwd" />
          <el-button size="small" type="primary" :disabled="saving || !cwd.trim()" @click="saveCwd">保存</el-button>
        </div>
      </el-popover>
    </span>
    <span class="cell activity">
      <span v-if="row.status && row.status !== '空闲'" class="clip" :title="row.status"
            :class="{ failed: row.status.startsWith('失败') }">{{ row.status }}</span>
      <time v-if="row.last_reply_at" class="reply-time" :title="`最近回复：${row.last_reply_at}`">{{ row.last_reply_at }}</time>
      <span v-else-if="!row.status || row.status === '空闲'" class="reply-time">暂无回复</span>
    </span>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import SortableOrderHandle from '@/components/SortableOrderHandle.vue'
import TriggerModeField from './TriggerModeField.vue'
import type { WechatBotOptions, WechatBotRow } from '@/api/wechatBots'
import { DIRECT_AGENTS, LOCAL_PEER, directoryLabel } from './layout'

const props = defineProps<{
  row: WechatBotRow
  indexInGroup: number
  groupSize: number
  options: WechatBotOptions | null
  saving: boolean
}>()

const emit = defineEmits<{
  save: [field: string, value: unknown]
}>()

const directAgents = computed(() => DIRECT_AGENTS.filter((c) => props.options?.direct.agent.includes(c.value)))
const cwd = ref(props.row.values.cwd ?? '')
const cwdOpen = ref(false)
watch(() => props.row.values.cwd, (v) => { cwd.value = v ?? '' })

function saveCwd() {
  if (!cwd.value.trim() || props.saving) return
  emit('save', 'cwd', cwd.value.trim())
  cwdOpen.value = false
}

</script>

<style scoped>
/* 行序号不填零、无底色，与组头字母标记区分 */
.row-order:not(:hover) {
  background: transparent;
  color: var(--el-text-color-secondary);
  font-weight: normal;
}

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

.activity {
  display: flex;
  align-items: center;
  gap: 8px;
}

.reply-time {
  color: var(--el-text-color-secondary);
  font-size: 11px;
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

.failed { color: var(--el-color-danger); }
.cwd-button { max-width: var(--wb-cwd-w); padding: 2px 4px; }
.cwd-button :deep(span) { overflow: hidden; text-overflow: ellipsis; }
.cwd-label { display: block; margin-bottom: 8px; font-size: 12px; }
.cwd-config { display: flex; align-items: center; gap: 8px; }
.cwd-config :deep(.el-input) { width: min(480px, 65vw); }
</style>
