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
          <div v-else-if="mode === 'status' && useSplitCurrentPreview && appearance !== 'field' && appearance !== 'inline'" class="trigger-status-content trigger-status-content--split">
            <span class="trigger-status-layer" :style="getCurrentStatusLayerStyle('fill')">{{ currentLabel }}</span>
            <span class="trigger-status-layer" :style="getCurrentStatusLayerStyle('empty')">{{ currentLabel }}</span>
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
            :class="{ 'item-preview--split': mode === 'status' && useSplitItemPreview(item), 'is-form-selector': mode === 'form' }"
            :style="getItemStyle(item)"
          >
            <NoteFormBadge
              v-if="mode === 'form'"
              :form="item.id"
              :show-label="true"
              text-color="#303133"
            />
            <template v-else-if="mode === 'status' && useSplitItemPreview(item)">
              <span class="item-preview-layer" :style="getStatusItemLayerStyle(item, 'fill')">
                {{ item.label }}
              </span>
              <span class="item-preview-layer" :style="getStatusItemLayerStyle(item, 'empty')">
                {{ item.label }}
              </span>
            </template>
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
  getOrderedNodeStatuses, 
  getNodeStyle,
  getNodeDisplayStyle,
  getNoteFormConfig,
  getNodeTypeConfig,
  getNodeStatusConfig,
  type NoteTypeAssignment,
  type NoteFormItem,
  type NodeTypeItem,
  type NodeStatusItem
} from '@/features/notes/nodeConfig';

const props = defineProps<{
  modelValue: string | null | undefined;
  mode: 'type' | 'status' | 'form';
  relatedType?: string | null; // For status mode to know color context
  customColor?: string | null;
  noteTypes?: NoteTypeAssignment[] | null;
  completionProgress?: number | null;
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

const options = computed(() => {
  if (props.mode === 'type') {
    return getOrderedNodeTypes();
  } else if (props.mode === 'form') {
    return getOrderedNoteForms();
  } else {
    return getOrderedNodeStatuses();
  }
});

const currentLabel = computed(() => {
  if (props.mode === 'type') {
    return getNodeTypeConfig(props.modelValue || 'general').label;
  } else if (props.mode === 'form') {
    return getNoteFormConfig(props.modelValue || 'note').label;
  } else {
    return getNodeStatusConfig(props.modelValue || 'idea').label;
  }
});

const currentStatusPreviewStyle = computed(() => {
  if (props.mode !== 'status') return null;
  return getNodeDisplayStyle(
    props.relatedType || 'general',
    props.modelValue || 'idea',
    props.customColor,
    props.noteTypes,
    props.completionProgress
  );
});

const currentStatusPreviewRatio = computed(() => {
  const ratio = currentStatusPreviewStyle.value?.partialFillRatio;
  return typeof ratio === 'number' && ratio > 0 && ratio < 1 ? ratio : null;
});

const useSplitCurrentPreview = computed(() => currentStatusPreviewRatio.value !== null);

const getCurrentStatusLayerStyle = (mode: 'fill' | 'empty') => {
  const style = currentStatusPreviewStyle.value;
  const ratio = currentStatusPreviewRatio.value ?? 0;
  if (!style) return {};
  return {
    color: mode === 'fill' ? style.fillTextColor : style.emptyTextColor,
    clipPath: mode === 'fill'
      ? `inset(0 ${(100 - ratio * 100).toFixed(2)}% 0 0)`
      : `inset(0 0 0 ${(ratio * 100).toFixed(2)}%)`
  };
};

const getStatusItemPreviewStyle = (statusId: string) => getNodeDisplayStyle(
  props.relatedType || 'general',
  statusId,
  props.customColor,
  props.noteTypes,
  statusId === 'done' ? 0.58 : null
);

const useSplitItemPreview = (item: NodeTypeItem | NodeStatusItem | NoteFormItem) => {
  if (props.mode !== 'status') return false;
  const ratio = getStatusItemPreviewStyle(item.id).partialFillRatio;
  return typeof ratio === 'number' && ratio > 0 && ratio < 1;
};

const getStatusItemLayerStyle = (item: NodeTypeItem | NodeStatusItem | NoteFormItem, mode: 'fill' | 'empty') => {
  const style = getStatusItemPreviewStyle(item.id);
  const ratio = style.partialFillRatio ?? 0;
  return {
    color: mode === 'fill' ? style.fillTextColor : style.emptyTextColor,
    clipPath: mode === 'fill'
      ? `inset(0 ${(100 - ratio * 100).toFixed(2)}% 0 0)`
      : `inset(0 0 0 ${(ratio * 100).toFixed(2)}%)`
  };
};

// Trigger Style (The button itself)
const nodeTriggerStyle = computed(() => {
  const minWidth = props.triggerMinWidth == null
    ? undefined
    : (typeof props.triggerMinWidth === 'number' ? `${props.triggerMinWidth}px` : props.triggerMinWidth);
  // We want the trigger to look like the node
  const typeId = props.mode === 'type' ? (props.modelValue || 'general') : (props.relatedType || 'general');
  const statusId = props.mode === 'status' ? (props.modelValue || 'idea') : 'idea'; // If type mode, use idea (default) style or just color?
  
  // If mode is type, we just show the color and a simple box
  if (props.mode === 'type') {
    const style = getNodeStyle(typeId, 'idea', props.customColor, props.noteTypes);
    return {
      borderColor: style.borderColor,
      color: style.color,
      backgroundColor: style.backgroundColor,
      borderWidth: style.borderWidth,
      borderStyle: style.borderStyle,
      minWidth
    };
  } else if (props.mode === 'form') {
    return {
      ...FORM_SELECTOR_STYLE,
      minWidth
    };
  } else {
    // If mode is status, we show the status style (border type etc)
    // We need to use getNodeStyle with the relatedType
    const style = getNodeDisplayStyle(typeId, statusId, props.customColor, props.noteTypes, props.completionProgress);
    return {
      borderColor: style.borderColor,
      color: style.color, // Usually type color
      backgroundColor: style.backgroundColor, // White or light color
      backgroundImage: style.backgroundImage,
      borderWidth: style.borderWidth,
      borderStyle: style.borderStyle,
      textDecoration: style.textDecoration,
      opacity: style.opacity,
      minWidth
    };
  }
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
const getItemStyle = (item: NodeTypeItem | NodeStatusItem | NoteFormItem) => {
  if (props.mode === 'type') {
    const i = item as NodeTypeItem;
    // For type options, use 'idea' style (default)
    const style = getNodeStyle(i.id, 'idea');
    return {
      borderColor: style.borderColor,
      color: style.color,
      borderWidth: style.borderWidth,
      borderStyle: style.borderStyle,
      backgroundColor: style.backgroundColor
    };
  } else if (props.mode === 'form') {
    return FORM_SELECTOR_STYLE;
  } else {
    // Status Preview
    // Use relatedType if available, else use a default type (e.g. 'task' or 'note') for context
    const style = getStatusItemPreviewStyle(item.id);
    return {
      borderColor: style.borderColor,
      color: style.color,
      backgroundColor: style.backgroundColor,
      backgroundImage: style.backgroundImage,
      borderWidth: style.borderWidth,
      borderStyle: style.borderStyle,
      textDecoration: style.textDecoration,
      opacity: style.opacity
    };
  }
};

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

.trigger-status-content {
  display: flex;
  align-items: center;
  min-width: 0;
  margin-right: 5px;
  flex: 1;
  justify-content: center;
}

.trigger-status-content--split {
  display: grid;
  width: 100%;
}

.trigger-status-layer {
  grid-area: 1 / 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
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

.item-preview--split {
  display: grid;
}

.item-preview-layer {
  grid-area: 1 / 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.item-preview:hover {
  transform: translateY(-1px);
  box-shadow: 0 2px 6px rgba(0,0,0,0.1);
  opacity: 1 !important; /* Ensure visibility */
}
</style>
