<template>
  <div class="node-selector-wrapper">
    <div class="label-row" v-if="showLabel">
      <span class="field-label">{{ label }}:</span>
      <el-tooltip v-if="showHelpIcon" content="点击查看属性说明" placement="top">
        <el-icon class="help-icon" @click="emit('showHelp')"><QuestionFilled /></el-icon>
      </el-tooltip>
    </div>
    
    <el-popover
      placement="bottom-start"
      :width="mode === 'type' ? 320 : 'max-content'"
      trigger="click"
      :popper-class="mode === 'type' ? 'node-selector-popper' : 'node-selector-popper node-list-selector-popper'"
      v-model:visible="popoverVisible"
      :disabled="disabled"
    >
      <template #reference>
        <div
          class="selector-trigger"
          :class="{ 'is-disabled': disabled, 'is-form-selector': mode === 'form', 'is-inline-selector': appearance === 'inline' }"
          :style="triggerStyle"
          @mouseenter="updateTriggerTooltip"
        >
          <div v-if="mode === 'form'" class="trigger-form-content">
            <NoteFormBadge :form="modelValue || 'note'" :show-label="true" text-color="#303133" />
          </div>
          <span v-else class="trigger-text">{{ currentLabel }}</span>
          <el-icon><ArrowDown /></el-icon>
        </div>
      </template>
      
      <div class="selector-options" :class="{ 'is-grid': mode === 'type', 'is-list': mode !== 'type' }">
        <div 
          v-for="item in options" 
          :key="item.id"
          class="selector-item"
          :class="{ active: modelValue === item.id, 'is-form-selector': mode === 'form' }"
          @click="selectItem(item.id)"
        >
          <div
            class="item-preview"
            :class="{ 'is-form-selector': mode === 'form' }"
            :style="getItemStyle(item)"
          >
            <NoteFormBadge
              v-if="mode === 'form'"
              :form="item.id"
              :show-label="true"
              text-color="#303133"
            />
            <template v-else>
              {{ item.label }}
            </template>
          </div>
        </div>
      </div>
    </el-popover>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import { selectorFieldStyle } from '@/features/notes/selectorPresentation';
import { QuestionFilled, ArrowDown } from '@element-plus/icons-vue';
import NoteFormBadge from './NoteFormBadge.vue';
import { 
  getOrderedNodeTypes, 
  getOrderedNoteForms,
  getNodeStyle,
  getNoteFormConfig,
  getNodeTypeConfig,
  type NoteTypeAssignment,
  type NoteFormItem,
  type NodeTypeItem,
} from '@/features/notes/nodeConfig';

const props = defineProps<{
  modelValue: string | null | undefined;
  mode: 'type' | 'form';
  relatedType?: string | null; // For status mode to know color context
  customColor?: string | null;
  noteTypes?: NoteTypeAssignment[] | null;
  label?: string;
  showLabel?: boolean;
  showHelpIcon?: boolean;
  triggerMinWidth?: string | number | null;
  appearance?: 'node' | 'field' | 'inline';
  disabled?: boolean;
}>();

const emit = defineEmits<{
  (e: 'update:modelValue', value: string): void;
  (e: 'change', value: string): void;
  (e: 'showHelp'): void;
}>();

const popoverVisible = ref(false);

const FORM_SELECTOR_STYLE = {
  borderColor: '#dcdfe6',
  color: '#303133',
  backgroundColor: '#ffffff',
  borderWidth: '1px',
  borderStyle: 'solid',
  opacity: '1'
};

const options = computed(() => props.mode === 'type' ? getOrderedNodeTypes() : getOrderedNoteForms());
const currentLabel = computed(() => props.mode === 'type'
  ? getNodeTypeConfig(props.modelValue || 'general').label
  : getNoteFormConfig(props.modelValue || 'note').label);

// Trigger Style (The button itself)
const nodeTriggerStyle = computed(() => {
  const minWidth = props.triggerMinWidth == null
    ? undefined
    : (typeof props.triggerMinWidth === 'number' ? `${props.triggerMinWidth}px` : props.triggerMinWidth);
  return props.mode === 'form'
    ? { ...FORM_SELECTOR_STYLE, minWidth }
    : { ...getNodeStyle(props.modelValue || 'general', props.customColor, props.noteTypes), minWidth };
});

// Item Style (In the dropdown)
const updateTriggerTooltip = (event: MouseEvent) => {
  const trigger = event.currentTarget as HTMLElement;
  const text = trigger.querySelector<HTMLElement>('.trigger-text, .trigger-form-content');
  trigger.title = text && text.scrollWidth > text.clientWidth ? currentLabel.value : '';
};

const triggerStyle = computed(() => {
  if (props.appearance === 'inline' && props.mode === 'form') return {
    ...nodeTriggerStyle.value, borderWidth: '0', backgroundColor: 'var(--el-fill-color-light, #f5f7fa)',
  };
  return selectorFieldStyle(nodeTriggerStyle.value,
    (props.appearance === 'field' && props.mode !== 'form') || props.appearance === 'inline', props.appearance === 'inline');
});
const getItemStyle = (item: NodeTypeItem | NoteFormItem) => (
  props.mode === 'form' ? FORM_SELECTOR_STYLE : getNodeStyle(item.id)
);

const selectItem = (id: string) => {
  if (props.disabled) return;
  emit('update:modelValue', id);
  emit('change', id);
  popoverVisible.value = false;
};
</script>

<style scoped>
.node-selector-wrapper {
  display: flex;
  align-items: center;
  gap: 8px;
}

.label-row {
  display: flex;
  align-items: center;
  gap: 4px;
}

.field-label {
  font-size: 12px;
  color: #606266;
  white-space: nowrap;
}

.help-icon {
  font-size: 14px;
  color: #909399;
  cursor: help;
}

.selector-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 10px;
  height: 28px; /* Slightly taller than mini */
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
  min-width: 100px;
  transition: all 0.2s;
  user-select: none;
}

.selector-trigger:hover {
  filter: brightness(0.95);
}

.selector-trigger.is-disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.selector-trigger.is-disabled:hover {
  filter: none;
}

.selector-trigger.is-form-selector:not(.is-inline-selector),
.item-preview.is-form-selector {
  color: #303133 !important;
  background: #ffffff !important;
  border-color: #dcdfe6 !important;
  opacity: 1 !important;
}

.selector-trigger.is-form-selector :deep(.note-form-badge),
.selector-trigger.is-form-selector :deep(.form-icon),
.selector-trigger.is-form-selector :deep(.form-label),
.item-preview.is-form-selector :deep(.note-form-badge),
.item-preview.is-form-selector :deep(.form-icon),
.item-preview.is-form-selector :deep(.form-label) {
  color: #303133 !important;
}

.trigger-text {
  margin-right: 5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.trigger-form-content {
  display: flex;
  align-items: center;
  min-width: 0;
  margin-right: 5px;
}

/* Dropdown Options */
:global(.el-popover.el-popper.node-list-selector-popper) {
  min-width: 0;
  --el-popover-padding: 5px;
}

.selector-options.is-list .item-preview {
  padding-inline: 8px;
  white-space: nowrap;
}

.selector-options {
  padding: 5px;
}

.selector-options.is-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}

.selector-options.is-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.selector-item {
  cursor: pointer;
}

.item-preview {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  border-radius: 4px;
  font-size: 12px;
  transition: all 0.1s;
  padding: 0 4px;
}

.item-preview:hover {
  transform: translateY(-1px);
  box-shadow: 0 2px 6px rgba(0,0,0,0.1);
  opacity: 1 !important; /* Ensure visibility */
}
</style>
