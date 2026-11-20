<template>
  <div class="trigger-mode-field">
    <el-select class="trigger" :model-value="mode" size="small" :disabled="disabled" :clearable="clearable"
               :placeholder="placeholder" @change="(v: unknown) => emit('mode', typeof v === 'string' && v ? v : null)">
      <el-option v-for="choice in choices" :key="choice.value" :label="choice.label" :value="choice.value"
                 @click="mode === choice.value && emit('mode', choice.value)" />
    </el-select>
    <el-popover v-if="mode === 'follow'" trigger="click" placement="bottom" width="max-content">
      <template #reference>
        <el-button class="minutes-button" link size="small" :disabled="disabled">{{ minutes ?? 10 }} 分钟</el-button>
      </template>
      <label class="duration-label">跟聊时长（分钟）</label>
      <el-input-number :model-value="minutes ?? 10" :min="1" :max="1440" size="small" controls-position="right"
                       :disabled="disabled" @change="(v: number | undefined) => v && emit('minutes', v)" />
    </el-popover>
  </div>
</template>

<script setup lang="ts">
defineProps<{
  mode?: string
  minutes?: number
  choices: { value: string; label: string }[]
  disabled?: boolean
  clearable?: boolean
  placeholder?: string
}>()
const emit = defineEmits<{ mode: [value: string | null]; minutes: [value: number] }>()
</script>

<style scoped>
.trigger-mode-field { display: flex; align-items: center; gap: 6px; }
.trigger { width: var(--wb-trigger-w); }
.minutes-button { font-size: 12px; }
.duration-label { display: block; margin-bottom: 8px; font-size: 12px; }
</style>
