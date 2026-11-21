<script setup lang="ts">
import { computed, ref } from 'vue';
import { ArrowDown } from '@element-plus/icons-vue';
import InlineEditableValue from '../../../components/InlineEditableValue.vue';
import { formatNoteProgress, NOTE_PROGRESS_HELP, NOTE_PROGRESS_PRESETS, parseNoteProgress } from '../noteProgress';

const props = defineProps<{ modelValue: string; identity: string; readonly?: boolean }>();
const emit = defineEmits<{ commit: [value: string]; preset: [value: string]; edit: []; cancel: [] }>();
const editing = ref(false);
const progress = computed(() => parseNoteProgress(props.modelValue));
const display = computed(() => formatNoteProgress(props.modelValue, progress.value));
const validate = (value: string) => parseNoteProgress(value).kind !== 'invalid';
const choose = (command: string | number | object) => {
  const preset = NOTE_PROGRESS_PRESETS.find(({ label }) => label === command);
  if (preset && !props.readonly) emit('preset', preset.label);
};
</script>

<template>
  <span class="note-progress-field">
    <InlineEditableValue :model-value="modelValue" :display-value="display" :identity="identity"
      label="进度" :readonly="readonly" :validate="validate" :hint="NOTE_PROGRESS_HELP"
      :class="{ 'is-discarded': progress.discarded && !editing }"
      @edit="editing = true; emit('edit')" @cancel="editing = false; emit('cancel')"
      @commit="value => { editing = false; emit('commit', value); }" />
    <el-dropdown v-if="!readonly && !editing" :key="identity" trigger="click" placement="bottom-start" @command="choose">
      <button type="button" class="progress-presets-trigger" aria-label="进度常用值" :title="NOTE_PROGRESS_HELP">
        <el-icon><ArrowDown /></el-icon>
      </button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item v-for="preset in NOTE_PROGRESS_PRESETS" :key="preset.value" :command="preset.label">
            {{ preset.label }}
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </span>
</template>

<style scoped>
.note-progress-field { display: inline-flex; align-items: center; min-width: 0; white-space: nowrap; }
.is-discarded :deep(.inline-property-value) { text-decoration: line-through; }
.progress-presets-trigger {
  display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 24px;
  padding: 0; border: 0; background: transparent; color: var(--el-text-color-secondary); cursor: pointer;
}
.progress-presets-trigger:hover { color: var(--el-color-primary); }
</style>
