<template>
  <div class="note-type-selector-wrapper" :style="replaceDropdownStyle">
    <div class="label-row" v-if="showLabel">
      <el-tooltip content="分类用于业务归类并决定节点颜色；支持多分类，按各分类权重混色。" placement="top">
        <button v-if="showHelpIcon" type="button" class="field-label help-label" @click="emit('showHelp')">{{ label }}:</button>
        <span v-else class="field-label">{{ label }}:</span>
      </el-tooltip>
    </div>

    <el-popover
      placement="bottom-start"
      :width="340"
      trigger="click"
      popper-class="note-type-selector-popper"
      v-model:visible="popoverVisible"
      :disabled="disabled"
    >
      <template #reference>
        <div
          class="selector-trigger"
          :class="{ 'is-disabled': disabled, 'is-inline-selector': appearance === 'inline' }"
          :style="triggerStyle"
          :title="mixedColorTooltip"
          @mouseenter="updateTriggerTooltip"
        >
          <span class="trigger-text">{{ summaryText }}</span>
          <el-icon><ArrowDown /></el-icon>
        </div>
      </template>

      <div class="selector-panel">
        <div v-if="showCategoryPicker" class="category-options" role="group" aria-label="选择类别">
          <button v-for="option in pickerOptions" :key="option.id" type="button"
            class="category-option" :style="getChipStyle(option.id)"
            @click="selectCategory(option.id)">{{ option.label }}</button>
        </div>
        <div v-if="!isUncategorized" class="selected-list">
          <div v-for="item in sortedValue" :key="item.key" class="selected-row">
            <el-select
              :model-value="item.key"
              size="small"
              class="selected-type-select"
              :teleported="false"
              popper-class="note-type-replace-popper"
              :style="getChipSelectStyle(item.key)"
              @visible-change="visible => handleReplaceSelectVisibleChange(item.key, visible)"
              @update:model-value="value => replaceType(item.key, value)"
            >
              <el-option
                v-for="option in getReplaceOptions(item.key)"
                :key="option.id"
                :label="option.label"
                :value="option.id"
              >
                <span class="replace-option-chip" :style="getChipStyle(option.id)">{{ option.label }}</span>
              </el-option>
            </el-select>
            <el-input-number
              :model-value="item.weight"
              :min="0"
              :max="100"
              :step="5"
              size="small"
              controls-position="right"
              class="weight-input"
              @update:model-value="value => updateWeight(item.key, value)"
            />
            <el-button text :icon="Close" @click="removeType(item.key)" />
          </div>
        </div>

        <div v-if="!isUncategorized && !addingCategory" class="add-section">
          <el-button
            size="small"
            plain
            :icon="Plus"
            :disabled="!canAddCategory"
            class="add-type-button"
            @click="addCategory"
          >
            添加分类
          </el-button>
        </div>

        <div class="panel-footer">
          <span v-if="!isUncategorized" class="mix-preview" :title="mixedColorTooltip">
            <span class="mix-preview-swatch" :style="{ backgroundColor: mixedColorHex }" />
            <span class="mix-preview-primary">{{ mixedColorPrimaryText }}</span>
            <span v-if="hasColorContribution" class="mix-preview-secondary">{{ mixedColorHex }}</span>
          </span>
          <el-button size="small" plain @click="managerVisible = true">管理分类</el-button>
        </div>
      </div>
    </el-popover>

    <NoteTypeManagerDialog v-model="managerVisible" @saved="handlePaletteSaved" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { selectorFieldStyle } from '@/features/notes/selectorPresentation';
import { ArrowDown, Close, Plus } from '@element-plus/icons-vue';
import NoteTypeManagerDialog from './NoteTypeManagerDialog.vue';
import {
  ensureNoteTypePaletteLoaded,
  getNodeTypeConfig,
  getOrderedNodeTypes,
  NOTE_CATEGORY_UNCATEGORIZED,
  normalizeNoteTypeAssignments,
  normalizeNoteTypeWeight,
  resolveNoteTypesColor,
  type NoteTypeAssignment
} from '@/features/notes/nodeConfig';
import { resolveMappedStandardColor } from '@/features/color-tools';
import { fromHex, getReadableTextColor } from '@/features/color-tools/colorToolkit';

const props = defineProps<{
  modelValue: NoteTypeAssignment[] | null | undefined;
  legacyType?: string | null;
  legacyColor?: string | null;
  label?: string;
  showLabel?: boolean;
  showHelpIcon?: boolean;
  disabled?: boolean;
  appearance?: 'node' | 'field' | 'inline';
}>();

const emit = defineEmits<{
  (e: 'update:modelValue', value: NoteTypeAssignment[]): void;
  (e: 'change', value: NoteTypeAssignment[]): void;
  (e: 'showHelp'): void;
}>();

const popoverVisible = ref(false);
const managerVisible = ref(false);
const addingCategory = ref(false);
const replaceDropdownColumns = ref(1);
const options = computed(() => getOrderedNodeTypes());
const fallbackType = computed(() => NOTE_CATEGORY_UNCATEGORIZED);
const normalizedValue = computed(() => normalizeNoteTypeAssignments(props.modelValue, fallbackType.value));
const sortedValue = computed(() => normalizedValue.value
  .map((item, originalIndex) => ({ ...item, originalIndex }))
  .sort((left, right) => {
    if (right.weight !== left.weight) return right.weight - left.weight;
    return left.originalIndex - right.originalIndex;
  }));
// “未分类”是空态；只有已有真实分类时，才进入权重与多分类编辑。
const isUncategorized = computed(() => normalizedValue.value.every(item => item.key === NOTE_CATEGORY_UNCATEGORIZED));
const pickerOptions = computed(() => options.value.filter(item => item.id !== NOTE_CATEGORY_UNCATEGORIZED && !isSelected(item.id)));
const canAddCategory = computed(() => pickerOptions.value.length > 0);
const showCategoryPicker = computed(() => isUncategorized.value || addingCategory.value);
const hasColorContribution = computed(() => normalizedValue.value.some(item => (
  item.key !== NOTE_CATEGORY_UNCATEGORIZED && item.weight > 0
)));
const REPLACE_OPTION_ROWS_PER_COLUMN = 10;

const formatSummaryEntry = (item: NoteTypeAssignment) => {
  const label = getNodeTypeConfig(item.key).label;
  return item.weight >= 100 ? label : `${label}${item.weight}`;
};

const summaryText = computed(() => sortedValue.value.map(formatSummaryEntry).join(',') || '-');
const mixedColorHex = computed(() => (
  resolveNoteTypesColor(normalizedValue.value, fallbackType.value)
  ?? '#FFFFFF'
));
const mixedStandardColor = computed(() => resolveMappedStandardColor(mixedColorHex.value, { range: 2, method: 'cie76' }));
const mixedColorPrimaryText = computed(() => hasColorContribution.value ? mixedStandardColor.value.displayName : '无颜色');
const mixedColorTooltip = computed(() => {
  if (!hasColorContribution.value) return '当前分类没有颜色';
  const color = mixedStandardColor.value;
  const labels = [color.zhNames[0], color.enNames[0]].filter(Boolean);
  return `当前混色：${mixedColorHex.value}；最接近标准色：${labels.join(' / ') || color.displayName} · ${color.hex}`;
});

const replaceDropdownStyle = computed(() => {
  const columns = Math.max(1, replaceDropdownColumns.value);
  const width = Math.max(196, columns * 160 + Math.max(0, columns - 1) * 6 + 12);
  return {
    '--replace-option-columns': String(columns),
    '--replace-option-rows': String(REPLACE_OPTION_ROWS_PER_COLUMN),
    '--replace-option-dropdown-width': `${width}px`
  };
});

const nodeTriggerStyle = computed(() => {
  const color = mixedColorHex.value;
  if (!hasColorContribution.value) {
    return {
      borderColor: '#dcdfe6',
      color: '#606266',
      backgroundColor: '#FFFFFF',
      borderWidth: '1px',
      borderStyle: 'solid'
    };
  }
  return {
    borderColor: color,
    color: getReadableTextColor(fromHex(color)),
    backgroundColor: color,
    borderWidth: '1px',
    borderStyle: 'solid'
  };
});

const updateTriggerTooltip = (event: MouseEvent) => {
  const trigger = event.currentTarget as HTMLElement;
  const text = trigger.querySelector<HTMLElement>('.trigger-text');
  trigger.title = [text && text.scrollWidth > text.clientWidth ? summaryText.value : '', mixedColorTooltip.value].filter(Boolean).join('\n');
};

const triggerStyle = computed(() => selectorFieldStyle(nodeTriggerStyle.value, props.appearance === 'field' || props.appearance === 'inline', props.appearance === 'inline'));

const emitValue = (value: NoteTypeAssignment[]) => {
  emit('update:modelValue', value);
  emit('change', value);
};

onMounted(() => {
  ensureNoteTypePaletteLoaded().catch(error => {
    console.warn('Failed to load note category palette:', error);
  });
});

watch(popoverVisible, value => {
  if (!value) { addingCategory.value = false; return; }
  // The backend palette is authoritative. Refresh when the user opens the
  // selector so every currently available category and its latest color show.
  ensureNoteTypePaletteLoaded(true).catch(error => {
    console.warn('Failed to refresh note category palette:', error);
  });
});

const isSelected = (typeKey: string) => normalizedValue.value.some(item => item.key === typeKey);
const getReplaceOptions = (currentKey: string) => {
  const occupiedKeys = new Set(
    normalizedValue.value
      .filter(item => item.key !== currentKey)
      .map(item => item.key)
  );
  return options.value.filter(item => item.id === currentKey || !occupiedKeys.has(item.id));
};

const getOptionColumnCount = (optionCount: number) => (
  Math.max(1, Math.ceil(optionCount / REPLACE_OPTION_ROWS_PER_COLUMN))
);

const getReplaceOptionColumnCount = (currentKey: string) => getOptionColumnCount(getReplaceOptions(currentKey).length);

const getChipStyle = (typeKey: string) => {
  const config = getNodeTypeConfig(typeKey);
  if (config.colorless) {
    return {
      borderColor: '#dcdfe6',
      color: '#606266',
      backgroundColor: '#FFFFFF',
      borderWidth: '1px',
      borderStyle: 'solid'
    };
  }
  const color = config.baseColor;
  return {
    borderColor: color,
    color: getReadableTextColor(fromHex(color)),
    backgroundColor: color,
    borderWidth: '1px',
    borderStyle: 'solid'
  };
};

const getChipSelectStyle = (typeKey: string) => {
  const style = getChipStyle(typeKey);
  return {
    '--chip-border-color': style.borderColor,
    '--chip-text-color': style.color,
    '--chip-bg-color': style.backgroundColor,
    '--chip-border-width': style.borderWidth,
    '--chip-border-style': style.borderStyle
  };
};

const addCategory = () => {
  if (props.disabled || !canAddCategory.value) return;
  addingCategory.value = true;
};

const selectCategory = (key: string) => {
  if (props.disabled || !pickerOptions.value.some(item => item.id === key)) return;
  const firstCategory = isUncategorized.value;
  const next = normalizedValue.value.filter(item => item.key !== NOTE_CATEGORY_UNCATEGORIZED);
  next.push({ key, weight: 100 });
  emitValue(normalizeNoteTypeAssignments(next, fallbackType.value));
  addingCategory.value = false;
  if (firstCategory) popoverVisible.value = false;
};

const updateWeight = (typeKey: string, value: unknown) => {
  if (props.disabled) return;
  const next = normalizedValue.value.map(item => item.key === typeKey
    ? { ...item, weight: normalizeNoteTypeWeight(value) }
    : item);
  emitValue(normalizeNoteTypeAssignments(next, fallbackType.value));
};

const replaceType = (currentKey: string, value: unknown) => {
  if (props.disabled) return;
  const nextKey = typeof value === 'string' ? value.trim() : '';
  if (!nextKey || nextKey === currentKey) return;
  const next = normalizedValue.value.map(item => item.key === currentKey
    ? { ...item, key: nextKey }
    : item);
  emitValue(normalizeNoteTypeAssignments(next, fallbackType.value));
};

const removeType = (typeKey: string) => {
  if (props.disabled) return;
  const next = normalizedValue.value.filter(item => item.key !== typeKey);
  emitValue(normalizeNoteTypeAssignments(next, NOTE_CATEGORY_UNCATEGORIZED));
};

const handlePaletteSaved = () => {
  managerVisible.value = false;
};

const handleReplaceSelectVisibleChange = (currentKey: string, visible: boolean) => {
  replaceDropdownColumns.value = visible ? getReplaceOptionColumnCount(currentKey) : 1;
};

</script>

<style scoped>
.note-type-selector-wrapper{display:flex;align-items:center;gap:8px}
.label-row{display:flex;align-items:center;gap:4px}
.field-label{font-size:12px;color:#606266;white-space:nowrap}
.help-label{border:0;padding:0;margin:0;background:transparent;font-family:inherit;line-height:inherit;cursor:help}
.selector-trigger{display:flex;align-items:center;justify-content:space-between;padding:0 10px;height:28px;border-radius:4px;cursor:pointer;font-size:12px;min-width:150px;transition:all .2s;user-select:none}
.selector-trigger:hover{filter:brightness(.97)}.selector-trigger.is-disabled{cursor:not-allowed;opacity:.6}.selector-trigger.is-disabled:hover{filter:none}
.trigger-text{margin-right:8px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.selector-panel{display:flex;flex-direction:column;gap:8px}
.category-options{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;max-height:320px;overflow-y:auto}
.category-option{min-width:0;padding:6px 8px;border-radius:4px;text-align:left;font:inherit;font-size:12px;cursor:pointer;overflow:hidden;white-space:nowrap;text-overflow:clip}
.category-option:hover{filter:brightness(.96)}
.category-option:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:-2px}
.mix-preview{display:inline-flex;align-items:center;gap:6px;min-width:0;white-space:nowrap}
.mix-preview-swatch{flex:none;width:12px;height:12px;border-radius:50%;border:1px solid #0f172a20}
.mix-preview-primary{font-size:12px;color:#606266}
.mix-preview-secondary{font-size:11px;color:#909399}
:global(.note-type-selector-popper){max-width:calc(100vw - 24px)}
.add-section{display:flex;flex-direction:column;gap:8px}
.add-type-button{width:100%}
.selected-list{display:flex;flex-direction:column;gap:8px}
.selected-row{display:grid;grid-template-columns:minmax(0,1fr) 88px 24px;align-items:center;gap:8px}
.selected-row > .el-button{width:24px;min-width:0;padding:0}
.selected-type-select{width:100%}
.selected-type-select:deep(.el-select__wrapper){
  background:var(--chip-bg-color,#fff);
  color:var(--chip-text-color,#606266);
  box-shadow:0 0 0 var(--chip-border-width,1px) var(--chip-border-color,#dcdfe6) inset;
  border-radius:6px;
}
.selected-type-select:deep(.el-select__selected-item),
.selected-type-select:deep(.el-select__caret){
  color:var(--chip-text-color,#606266);
}
.replace-option-chip{display:flex;align-items:center;justify-content:center;min-height:26px;padding:0 8px;border-radius:6px;font-size:12px}
.weight-input{width:100%;min-width:0}
.panel-footer{display:flex;align-items:center;justify-content:space-between;gap:12px;font-size:12px;color:#909399;line-height:1.4}
.panel-footer > .el-button:last-child{margin-left:auto}
:deep(.note-type-replace-popper.el-popper){width:min(var(--replace-option-dropdown-width, 320px), calc(100vw - 48px)) !important;max-width:calc(100vw - 48px) !important;min-width:min(var(--replace-option-dropdown-width, 320px), calc(100vw - 48px)) !important}
:deep(.note-type-replace-popper .el-select-dropdown__wrap){max-height:none !important}
:deep(.note-type-replace-popper .el-select-dropdown__list),
:deep(.note-type-replace-popper .el-scrollbar__view){display:grid;grid-auto-flow:column;grid-template-rows:repeat(var(--replace-option-rows, 10), minmax(0, auto));grid-auto-columns:minmax(156px, 1fr);gap:4px;padding:4px}
:deep(.note-type-replace-popper .el-select-dropdown__item){display:flex;align-items:stretch;height:auto;min-height:0;padding:0;line-height:1;background:transparent}
:deep(.note-type-replace-popper .el-select-dropdown__item.is-hovering),
:deep(.note-type-replace-popper .el-select-dropdown__item.is-selected){background:transparent}
:deep(.note-type-replace-popper .el-select-dropdown__item .replace-option-chip){width:100%;min-height:0;justify-content:flex-start;padding:4px 8px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;line-height:1.2}
:deep(.note-type-replace-popper .el-select-dropdown__item.is-selected .replace-option-chip){box-shadow:0 0 0 1px rgba(64,158,255,.28) inset}
:deep(.note-type-replace-popper .el-select-dropdown__item.is-hovering .replace-option-chip){transform:translateY(-1px);box-shadow:0 2px 8px rgba(15,23,42,.08)}

@media (max-width: 540px) {
  .mix-preview{align-items:flex-start;flex-direction:column}
}
</style>
