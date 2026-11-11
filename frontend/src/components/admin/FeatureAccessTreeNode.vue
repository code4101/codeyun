<template>
  <div class="access-node">
    <div class="node-row" :class="[dropClass, `permission-${configuredDecision}`]" @dragover="handleDragOver" @dragleave="handleDragLeave" @drop="handleDrop">
      <div class="node-main" :style="{ paddingLeft: `${depth * 18}px` }">
        <div class="node-label">
        <span v-if="drag" class="drag-handle" :draggable="!drag.busy.value" title="拖动调整全局目录" aria-label="拖动调整全局目录" @dragstart="handleDragStart" @dragend="clearDrag">⠿</span>
        <button
          v-if="hasChildren"
          class="node-toggle"
          type="button"
          :aria-label="collapsed ? `展开${item.title}` : `收起${item.title}`"
          :aria-expanded="!collapsed"
          :title="collapsed ? '展开目录' : '收起目录'"
          @click="emit('toggle-collapse', item.key)"
        >
          <el-icon><ArrowRight /></el-icon>
        </button>
        <span v-else class="node-toggle-placeholder" aria-hidden="true" />
        <span class="node-title" :title="sourceLabel">{{ item.title }}</span>
        <span v-if="dropClass" class="drop-label">{{ dropLabel }}</span>
        </div>
      </div>

      <div class="node-actions">
        <el-select size="small" :model-value="configuredDecision" :disabled="disabled"
          :aria-label="`${item.title}的权限`" popper-class="permission-decision-popper" :fit-input-width="true" @change="handleDecisionChange">
          <template #prefix>
            <el-icon class="permission-state-icon" aria-hidden="true"><component :is="selectedState.icon" /></el-icon>
          </template>
          <el-option v-for="state in permissionStates" :key="state.value" :value="state.value" :label="state.label"
            :class="['permission-option', `permission-${state.value}`]">
            <el-icon aria-hidden="true"><component :is="state.icon" /></el-icon>
            <span>{{ state.label }}</span>
          </el-option>
        </el-select>
      </div>
      <div class="node-batch-action">
        <el-button v-if="mismatchedKeys.has(item.key)" text type="primary" size="small"
          :disabled="disabled" @click="emit('apply-to-descendants', item.key)">应用到子节点</el-button>
      </div>
    </div>

    <div v-if="hasChildren" v-show="!collapsed" class="node-children">
      <FeatureAccessTreeNode
        v-for="child in item.children"
        :key="child.key"
        :item="child"
        :depth="depth + 1"
        :subject-kind="subjectKind"
        :disabled="disabled"
        :collapsed-keys="collapsedKeys"
        :mismatched-keys="mismatchedKeys"
        @apply-to-descendants="key => emit('apply-to-descendants', key)"
        @change-decision="forwardDecisionChange"
        @toggle-collapse="forwardToggleCollapse"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ArrowRight, CircleCheck, Hide, CircleClose } from '@element-plus/icons-vue'
import { computed, inject } from 'vue'
import { canDropDirectory, directoryDragKey, directoryDropPosition } from '@/features/access/directoryDrag'

import type { FeatureAccessDecision, FeatureAccessTreeItem } from '@/api/access'

defineOptions({
  name: 'FeatureAccessTreeNode',
})

const props = defineProps<{
  item: FeatureAccessTreeItem
  depth: number
  subjectKind: 'anonymous' | 'user' | 'superuser'
  disabled?: boolean
  mismatchedKeys: ReadonlySet<string>
  collapsedKeys: ReadonlySet<string>
}>()

const emit = defineEmits<{
  (event: 'change-decision', key: string, decision: FeatureAccessDecision): void
  (event: 'toggle-collapse', key: string): void
  (event: 'apply-to-descendants', key: string): void
}>()

// Match the row appearance to the configured state shown in its select.
const configuredDecision = computed(() => props.item.configured_decision
  ?? props.item.effective_decision ?? (props.item.effective_value ? 'allow' : 'deny'))
const permissionStates = [
  { value: 'allow', label: '可用', icon: CircleCheck },
  { value: 'hidden', label: '隐藏', icon: Hide },
  { value: 'deny', label: '禁用', icon: CircleClose },
] as const
const selectedState = computed(() => permissionStates.find(state => state.value === configuredDecision.value) ?? permissionStates[0])
const hasChildren = computed(() => props.item.children.length > 0)
const collapsed = computed(() => props.collapsedKeys.has(props.item.key))
const drag = inject(directoryDragKey, null)
const dropClass = computed(() => drag?.hover.value?.targetKey === props.item.key ? `drop-${drag.hover.value.position}` : '')
const dropLabel = computed(() => {
  const position = drag?.hover.value?.position
  return position === 'inside' ? `移入「${props.item.title}」成为子节点` : position === 'before' ? `放在「${props.item.title}」前，与它同级` : `放在「${props.item.title}」后，与它同级`
})
const clearDrag = () => {
  if (drag) { drag.source.value = null; drag.hover.value = null }
}
const handleDragStart = (event: DragEvent) => {
  if (!drag || drag.busy.value || !event.dataTransfer) { event.preventDefault(); return }
  drag.source.value = props.item
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', props.item.key)
}
const handleDragOver = (event: DragEvent) => {
  if (!drag?.source.value || drag.busy.value) return
  const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const position = directoryDropPosition((event.clientY - bounds.top) / bounds.height, props.item)
  if (!canDropDirectory(drag.source.value, props.item, position)) { drag.hover.value = null; return }
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  drag.hover.value = { key: drag.source.value.key, targetKey: props.item.key, position }
}
const handleDragLeave = (event: DragEvent) => {
  if (event.relatedTarget instanceof Node && (event.currentTarget as HTMLElement).contains(event.relatedTarget)) return
  if (drag?.hover.value?.targetKey === props.item.key) drag.hover.value = null
}
const handleDrop = (event: DragEvent) => {
  if (!drag || drag.busy.value || drag.hover.value?.targetKey !== props.item.key) return
  event.preventDefault()
  const drop = drag.hover.value
  clearDrag()
  void drag.move(drop)
}

const sourceLabel = computed(() => {
  if (props.item.source === 'superuser') {
    return '超管默认允许'
  }
  if (props.item.source === 'ancestor_denied') {
    return '受上级关闭影响'
  }
  if (props.item.local_decision === 'inherit') {
    return props.subjectKind === 'anonymous' ? '使用注册表默认'
      : props.subjectKind === 'superuser' ? '超管默认允许' : '继承游客'
  }
  if (props.subjectKind === 'anonymous') {
    return props.item.local_decision === 'allow' ? '本节点默认开放' : '本节点默认关闭'
  }
  return props.item.local_decision === 'allow' ? '本节点强制允许' : '本节点强制禁止'
})

const handleDecisionChange = (decision: string | number | boolean | undefined) => {
  if (decision !== 'hidden' && decision !== 'allow' && decision !== 'deny') {
    return
  }
  emit('change-decision', props.item.key, decision)
}

const forwardDecisionChange = (key: string, decision: FeatureAccessDecision) => {
  emit('change-decision', key, decision)
}

const forwardToggleCollapse = (key: string) => {
  emit('toggle-collapse', key)
}
</script>

<style scoped>
.access-node, .node-children { display: contents; }
.node-row { position: relative; display: table-row; }
.node-main, .node-actions, .node-batch-action { border-bottom: 1px solid #f0f2f5; vertical-align: middle; }
.node-row:hover { background: #fafbfc; }
.node-main { display: table-cell; padding-top: 7px; padding-bottom: 7px; }
.node-label { display: flex; align-items: center; gap: 8px; white-space: nowrap; }
.node-title { color: #303133; font-size: 14px; line-height: 20px; }
/* Keep content readable; state identity belongs to the compact control. */
.permission-hidden .node-title { color: #7b818a; }
.node-actions :deep(.el-select__wrapper) {
  background: var(--permission-fill);
  box-shadow: 0 0 0 1px var(--permission-border) inset;
}
.node-actions :deep(.el-select__wrapper:hover) { box-shadow: 0 0 0 1px var(--permission-color) inset; }
.node-actions :deep(.el-select__wrapper.is-focused) { outline: 2px solid var(--permission-border); outline-offset: 2px; }
.node-actions :deep(.el-select__selected-item),
.node-actions :deep(.el-select__prefix),
.node-actions :deep(.el-select__caret) { color: var(--permission-color); }
.permission-state-icon { font-size: 14px; }
.node-actions { display: table-cell; padding: 5px 0 5px 12px; }
.node-batch-action { display: table-cell; padding-left: 8px; white-space: nowrap; }
/* Two-character states size the control; padding and arrow keep their native size. */
.node-actions :deep(.el-select) { width: max-content; }
.node-actions :deep(.el-select__selection) { flex: none; width: 2em; }

.node-toggle, .node-toggle-placeholder { width: 20px; height: 20px; flex: 0 0 20px; }
.node-toggle { display: inline-flex; align-items: center; justify-content: center; padding: 0; color: #606266; cursor: pointer; background: transparent; border: 0; border-radius: 4px; }
.node-toggle:hover, .node-toggle:focus-visible { color: #409eff; background: #ecf5ff; outline: 2px solid #b3d8ff; }
.node-toggle .el-icon { transition: transform .15s ease; }
.node-toggle[aria-expanded='true'] .el-icon { transform: rotate(90deg); }
.drag-handle { cursor: grab; color: #909399; font-size: 20px; user-select: none; }
.node-row.drop-inside { background: #ecf5ff; outline: 2px solid #409eff; }
.drop-label { color: #409eff; font-size: 12px; }
</style>

<style>
/* Shared tokens prevent selected values and teleported options drifting apart. */
.permission-allow { --permission-color: #4b5563; --permission-fill: #fff; --permission-border: #dcdfe6; }
.permission-hidden { --permission-color: #7b818a; --permission-fill: #f3f4f6; --permission-border: #e1e3e8; }
.permission-deny { --permission-color: #b25252; --permission-fill: #fff3f2; --permission-border: #eed0ce; }
.permission-decision-popper .permission-option {
  display: flex; align-items: center; gap: 6px; padding-inline: 10px;
  color: var(--permission-color); font-size: 12px;
}
.permission-decision-popper .permission-option.is-selected { color: var(--permission-color); font-weight: 600; background: var(--permission-fill); }
.permission-decision-popper .permission-option.is-hovering { color: var(--permission-color); background: #f5f7fa; }
.permission-decision-popper .permission-option .el-icon { font-size: 14px; }
</style>
