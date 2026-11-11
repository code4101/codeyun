<template>
  <div class="access-node">
    <div class="node-row" :class="dropClass" @dragover="handleDragOver" @dragleave="handleDragLeave" @drop="handleDrop">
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
        <span v-if="item.local_decision === 'inherit' || (item.local_decision === 'allow' && !item.effective_value)" class="node-effective" :class="{ 'is-allowed': item.effective_value }" :title="sourceLabel">{{ item.visible === false ? '隐藏' : item.effective_value ? '可用' : '禁用' }}</span>
        <span v-if="dropClass" class="drop-label">{{ dropLabel }}</span>
        </div>
      </div>

      <div class="node-actions">
        <el-select size="small" :model-value="item.effective_decision ?? (item.effective_value ? 'allow' : 'deny')" :disabled="disabled"
          :aria-label="`${item.title}的权限`" popper-class="permission-decision-popper" :fit-input-width="true" @change="handleDecisionChange">
          <el-option value="allow" label="可用" />
          <el-option value="hidden" label="隐藏" />
          <el-option value="deny" label="禁用" />
        </el-select>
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
        @change-decision="forwardDecisionChange"
        @toggle-collapse="forwardToggleCollapse"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ArrowRight } from '@element-plus/icons-vue'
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
  collapsedKeys: ReadonlySet<string>
}>()

const emit = defineEmits<{
  (event: 'change-decision', key: string, decision: FeatureAccessDecision): void
  (event: 'toggle-collapse', key: string): void
}>()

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
.node-main, .node-actions { border-bottom: 1px solid #f0f2f5; vertical-align: middle; }
.node-row:hover { background: #fafbfc; }
.node-main { display: table-cell; padding-top: 7px; padding-bottom: 7px; }
.node-label { display: flex; align-items: center; gap: 8px; white-space: nowrap; }
.node-title { color: #303133; font-size: 14px; line-height: 20px; }
.node-effective { font-size: 12px; color: #909399; }
.node-effective.is-allowed { color: #67a83c; }
.node-actions { display: table-cell; padding: 5px 0 5px 12px; }
/* Two-character states size the control; padding and arrow keep their native size. */
.node-actions :deep(.el-select) { width: max-content; }
.node-actions :deep(.el-select__selection) { flex: none; width: 2em; }
:global(.permission-decision-popper .el-select-dropdown__item) { padding-inline: 12px; }
.node-toggle, .node-toggle-placeholder { width: 20px; height: 20px; flex: 0 0 20px; }
.node-toggle { display: inline-flex; align-items: center; justify-content: center; padding: 0; color: #606266; cursor: pointer; background: transparent; border: 0; border-radius: 4px; }
.node-toggle:hover, .node-toggle:focus-visible { color: #409eff; background: #ecf5ff; outline: 2px solid #b3d8ff; }
.node-toggle .el-icon { transition: transform .15s ease; }
.node-toggle[aria-expanded='true'] .el-icon { transform: rotate(90deg); }
.drag-handle { cursor: grab; color: #909399; font-size: 20px; user-select: none; }
.node-row.drop-inside { background: #ecf5ff; outline: 2px solid #409eff; }
.drop-label { color: #409eff; font-size: 12px; }
</style>
